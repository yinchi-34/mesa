"""Maze 单元测试：结构化定层 Schema、护栏校正与 Mock LLM 注入。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from maze import (
    CanonicalKey,
    LLMClientError,
    MazeAnalyzer,
    MazeDecision,
    RoutingDecision,
    RuleCarrier,
    RuleTier,
)
from pearl import SignalEvent, SignalSource


class MockLLMClient:
    """可注入的离线 Mock LLM 客户端。"""

    def __init__(self, response: str | dict[str, Any]) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system_prompt: str, user_prompt: str) -> str | dict[str, Any]:
        self.calls.append((system_prompt, user_prompt))
        return self.response


def _sample_event(text: str = "在异步接口中禁止使用阻塞式调用。") -> SignalEvent:
    return SignalEvent(
        source=SignalSource.REVIEW,
        host_repo="device-ai-agent",
        session_id="s-1",
        raw_content=text,
    )


def test_canonical_key_normalizes_and_accepts_tuple() -> None:
    key_a = CanonicalKey(domain="Python_Async ", constraint=" No Blocking IO!")
    key_b = CanonicalKey.model_validate(("python-async", "no-blocking-io"))
    assert key_a == key_b
    assert key_a.as_tuple() == ("python-async", "no-blocking-io")


def test_maze_decision_enforces_cradle_candidate_invariants() -> None:
    with pytest.raises(ValidationError):
        MazeDecision(
            tier=RuleTier.L1_GLOBAL,
            routing=RoutingDecision.CRADLE_CANDIDATE,
            canonical_key=None,
            rule_content="某条规则",
        )

    with pytest.raises(ValidationError):
        MazeDecision(
            tier=RuleTier.L3_PROJECT,
            routing=RoutingDecision.CRADLE_CANDIDATE,
            canonical_key=CanonicalKey(domain="repo", constraint="local-only"),
            rule_content="本仓库路由前缀固定为 /api/v2",
        )


def test_maze_analyzer_parses_fenced_json_for_cradle_candidate() -> None:
    fenced = (
        "```json\n"
        + json.dumps(
            {
                "tier": "L2_STACK",
                "carrier": "rule",
                "routing": "CRADLE_CANDIDATE",
                "canonical_key": ["Python_Async", "Avoid_Blocking_Sleep"],
                "rule_content": "异步函数中禁止调用阻塞式 time.sleep，统一改用 asyncio.sleep。",
                "rationale": "Python 异步栈通用约束",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    client = MockLLMClient(fenced)
    decision = MazeAnalyzer(client).analyze(_sample_event())

    assert len(client.calls) == 1
    assert decision.tier == RuleTier.L2_STACK
    assert decision.carrier == RuleCarrier.RULE
    assert decision.routing == RoutingDecision.CRADLE_CANDIDATE
    assert decision.canonical_key == CanonicalKey(domain="python-async", constraint="avoid-blocking-sleep")


@pytest.mark.parametrize("local_tier", ["L3_PROJECT", "L4_LOCAL"])
def test_maze_analyzer_downgrades_local_tiers_from_cradle_candidate(local_tier: str) -> None:
    """即使 LLM 误将 L3/L4 判为 CRADLE_CANDIDATE，护栏也必须强制降级为 HOST_LOCAL。"""
    client = MockLLMClient(
        {
            "tier": local_tier,
            "carrier": "rule",
            "routing": "CRADLE_CANDIDATE",
            "canonical_key": {"domain": "device-agent", "constraint": "custom-port"},
            "rule_content": "本项目设备模拟器固定监听 18080 端口。",
            "rationale": "模型误判",
        }
    )
    decision = MazeAnalyzer(client).analyze(_sample_event("设备模拟器监听 18080"))

    assert decision.tier == RuleTier(local_tier)
    assert decision.routing == RoutingDecision.HOST_LOCAL
    assert decision.canonical_key is None
    assert "护栏校正" in decision.rationale


def test_maze_analyzer_raises_on_invalid_json() -> None:
    client = MockLLMClient("not-valid-json")
    with pytest.raises(LLMClientError):
        MazeAnalyzer(client).analyze(_sample_event())
