"""下半环端到端测试（Pearl -> Maze -> Cradle）与 mesa CLI 入口测试。"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cradle import CradleStore
from maze import MazeAnalyzer, RoutingDecision, RuleTier
from mesa import IngestStatus, LowerLoopPipeline
from mesa.cli import main as cli_main
from pearl import PearlCollector, SignalSource


class ScriptedLLMClient:
    """按输入内容返回确定性 MazeDecision JSON 的测试桩，用于验证端到端语义合并与路由。"""

    def __init__(self, handler: Callable[[str], dict[str, Any]]) -> None:
        self.handler = handler
        self.call_count = 0

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        _ = system_prompt
        self.call_count += 1
        return self.handler(user_prompt)


def test_e2e_transient_network_error_blocked_by_pearl(tmp_path: Path) -> None:
    """场景 1：瞬时网络报错被 Pearl 前置过滤拦截，不调用 Maze，不写入 Cradle。"""
    client = ScriptedLLMClient(lambda _: pytest.fail("瞬时噪音不应进入 Maze"))
    with CradleStore(tmp_path / "cradle.db") as store:
        pipeline = LowerLoopPipeline(
            collector=PearlCollector(),
            analyzer=MazeAnalyzer(client),
            store=store,
        )
        outcome = pipeline.ingest(
            source=SignalSource.CI_FAILURE,
            host_repo="device-ai-agent",
            session_id="ci-run-501",
            payload="httpx.ConnectTimeout: Connection timed out after 30s (HTTP 502 Bad Gateway)",
        )
        assert outcome.status == IngestStatus.FILTERED_NOISE
        assert outcome.filtered_reason is not None
        assert outcome.decision is None
        assert outcome.entry is None
        assert client.call_count == 0
        assert store.list_entries() == []


@pytest.mark.parametrize(
    ("tier", "payload"),
    [
        ("L3_PROJECT", "device-ai-agent 的蓝牙固件配置必须写入 configs/ble_profiles.toml。"),
        ("L4_LOCAL", "我本机 WSL 调试时默认使用 19000 端口避免冲突。"),
    ],
)
def test_e2e_l3_l4_rules_routed_to_host_local_not_cradle(tmp_path: Path, tier: str, payload: str) -> None:
    """场景 2：L3/L4 本地项目规则被 Maze 路由至 HOST_LOCAL 且不写入 Cradle。"""
    client = ScriptedLLMClient(
        lambda _: {
            "tier": tier,
            "carrier": "rule",
            "routing": "HOST_LOCAL",
            "canonical_key": None,
            "rule_content": payload,
            "rationale": "仅限当前项目或本机生效",
        }
    )
    with CradleStore(tmp_path / "cradle.db") as store:
        pipeline = LowerLoopPipeline(
            collector=PearlCollector(),
            analyzer=MazeAnalyzer(client),
            store=store,
        )
        outcome = pipeline.ingest(
            source=SignalSource.CORRECTION,
            host_repo="device-ai-agent",
            session_id="sess-local-1",
            payload=payload,
        )
        assert outcome.status == IngestStatus.ROUTED_NON_CRADLE
        assert outcome.decision is not None
        assert outcome.decision.tier == RuleTier(tier)
        assert outcome.decision.routing == RoutingDecision.HOST_LOCAL
        assert outcome.entry is None
        assert store.list_entries() == []


def test_e2e_three_paraphrased_l1_l2_rules_merge_to_ref_count_3_with_session_idempotency(
    tmp_path: Path,
) -> None:
    """场景 3：3 条表述不同但语义相同的 L1/L2 规则合并为 1 条且 ref_count == 3，同会话重复提交不重复累加。"""
    client = ScriptedLLMClient(
        lambda _: {
            "tier": "L2_STACK",
            "carrier": "rule",
            "routing": "CRADLE_CANDIDATE",
            "canonical_key": {"domain": "python-async", "constraint": "no-blocking-sleep-in-coroutine"},
            "rule_content": "Python 异步协程内禁止调用阻塞式 time.sleep，须使用 asyncio.sleep。",
            "rationale": "跨仓库 Python 异步栈通用规则",
        }
    )
    paraphrases = [
        ("device-ai-agent", "sess-a", SignalSource.REVIEW, "协程函数里不要写 time.sleep，会阻塞事件循环。"),
        ("device-ai-agent", "sess-a", SignalSource.CORRECTION, "再次提醒：同一个会话里别用同步 sleep！"),
        (
            "device-ai-agent",
            "sess-b",
            SignalSource.CI_FAILURE,
            "FAILED tests/test_ws.py - blocking time.sleep detected",
        ),
        (
            "chat-web-backend",
            "sess-c",
            SignalSource.SELF_CHECK,
            "检测到 async def 中误用了阻塞等待，应改用 asyncio.sleep。",
        ),
    ]

    with CradleStore(tmp_path / "cradle.db") as store:
        pipeline = LowerLoopPipeline(
            collector=PearlCollector(),
            analyzer=MazeAnalyzer(client),
            store=store,
        )
        outcomes = [
            pipeline.ingest(source=src, host_repo=repo, session_id=sess, payload=text)
            for repo, sess, src, text in paraphrases
        ]

        assert outcomes[0].status == IngestStatus.CRADLE_CREATED
        assert outcomes[1].status == IngestStatus.CRADLE_DEDUPLICATED
        assert outcomes[2].status == IngestStatus.CRADLE_INCREMENTED
        assert outcomes[3].status == IngestStatus.CRADLE_INCREMENTED

        entries = store.list_entries()
        assert len(entries) == 1
        entry = entries[0]
        assert entry.ref_count == 3
        assert entry.generation == 0
        assert entry.lfu_score == 3.0
        assert [(s.host_repo, s.session_id) for s in entry.sources] == [
            ("device-ai-agent", "sess-a"),
            ("device-ai-agent", "sess-b"),
            ("chat-web-backend", "sess-c"),
        ]

        ready = store.list_ready_candidates(min_ref_count=3)
        assert len(ready) == 1
        assert ready[0].fingerprint == entry.fingerprint


def test_cli_ingest_and_cradle_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """验证 mesa CLI 串联 ingest 与 cradle list 命令（支持 --json 与 --offline）。"""
    db = tmp_path / "cli-cradle.db"
    client = ScriptedLLMClient(
        lambda _: {
            "tier": "L1_GLOBAL",
            "carrier": "rule",
            "routing": "CRADLE_CANDIDATE",
            "canonical_key": {"domain": "testing", "constraint": "forbid-weakening-assertions"},
            "rule_content": "禁止通过放宽断言或跳过用例使失败测试通过。",
            "rationale": "全局测试纪律",
        }
    )

    rc = cli_main(
        [
            "ingest",
            "--source",
            "ci_failure",
            "--repo",
            "device-ai-agent",
            "--session",
            "run-1",
            "--payload",
            "FAILED tests/test_core.py::test_guard - AssertionError: assertion weakened",
            "--db",
            str(db),
            "--json",
        ],
        llm_client=client,
    )
    assert rc == 0
    ingest_out = json.loads(capsys.readouterr().out)
    assert ingest_out["status"] == "cradle_created"
    assert ingest_out["entry"]["ref_count"] == 1

    rc_list = cli_main(["cradle", "list", "--db", str(db), "--json"])
    assert rc_list == 0
    list_out = json.loads(capsys.readouterr().out)
    assert len(list_out) == 1
    assert list_out[0]["tier"] == "L1_GLOBAL"

    # 验证 --offline 演示模式无须外部 API Key 即可跑通 CLI
    rc_offline = cli_main(
        [
            "ingest",
            "--source",
            "ci_failure",
            "--repo",
            "device-ai-agent",
            "--session",
            "run-2",
            "--payload",
            "HTTP 502 Bad Gateway from upstream mirror",
            "--db",
            str(db),
            "--offline",
        ]
    )
    assert rc_offline == 0
    assert "前置过滤" in capsys.readouterr().out
