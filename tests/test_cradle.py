"""Cradle 单元测试：确定性指纹、SQLite 持久化、同会话幂等去重与阈值查询。"""

from __future__ import annotations

from pathlib import Path

import pytest

from cradle import CradleStore, compute_fingerprint, default_cradle_db_path
from maze import CanonicalKey, MazeDecision, RoutingDecision, RuleCarrier, RuleTier
from pearl import SignalEvent, SignalSource


def _candidate_decision(
    *,
    tier: RuleTier = RuleTier.L2_STACK,
    carrier: RuleCarrier = RuleCarrier.RULE,
    domain: str = "python-async",
    constraint: str = "no-blocking-io",
    rule_content: str = "异步协程内禁止执行阻塞式 IO 或 sleep。",
) -> MazeDecision:
    return MazeDecision(
        tier=tier,
        carrier=carrier,
        routing=RoutingDecision.CRADLE_CANDIDATE,
        canonical_key=CanonicalKey(domain=domain, constraint=constraint),
        rule_content=rule_content,
    )


def _event(repo: str, session: str, content: str) -> SignalEvent:
    return SignalEvent(
        source=SignalSource.REVIEW,
        host_repo=repo,
        session_id=session,
        raw_content=content,
    )


def test_compute_fingerprint_is_deterministic_and_sensitive_to_dimensions() -> None:
    fp1 = compute_fingerprint(RuleTier.L2_STACK, RuleCarrier.RULE, ("Python_Async", "No Blocking IO"))
    fp2 = compute_fingerprint("L2_STACK", "rule", CanonicalKey(domain="python-async", constraint="no-blocking-io"))
    fp_skill = compute_fingerprint(RuleTier.L2_STACK, RuleCarrier.SKILL, ("python-async", "no-blocking-io"))
    fp_l1 = compute_fingerprint(RuleTier.L1_GLOBAL, RuleCarrier.RULE, ("python-async", "no-blocking-io"))

    assert fp1 == fp2
    assert len(fp1) == 64
    assert fp1 != fp_skill
    assert fp1 != fp_l1


def test_default_cradle_db_path_honors_env_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("MESA_CRADLE_DB", raising=False)
    monkeypatch.setenv("MESA_HOME", str(tmp_path / "custom-mesa"))
    assert default_cradle_db_path() == tmp_path / "custom-mesa" / "cradle.db"

    explicit = tmp_path / "override.db"
    monkeypatch.setenv("MESA_CRADLE_DB", str(explicit))
    assert default_cradle_db_path() == explicit


def test_upsert_merges_and_deduplicates_same_repo_and_session(tmp_path: Path) -> None:
    db = tmp_path / "cradle.db"
    decision = _candidate_decision()

    with CradleStore(db) as store:
        r1 = store.upsert(_event("device-ai-agent", "sess-1", "表述 A"), decision)
        assert r1.created is True
        assert r1.incremented is True
        assert r1.entry.ref_count == 1
        assert r1.entry.generation == 0
        assert r1.entry.lfu_score == 1.0

        # 同一 host_repo + session_id 重复触发：幂等，不累加 ref_count
        r_dup = store.upsert(_event("device-ai-agent", "sess-1", "表述 A 重复提交"), decision)
        assert r_dup.created is False
        assert r_dup.incremented is False
        assert r_dup.deduplicated is True
        assert r_dup.entry.ref_count == 1
        assert len(r_dup.entry.sources) == 1

        # 同一仓库不同会话 + 另一仓库：依次累加至 3
        r2 = store.upsert(_event("device-ai-agent", "sess-2", "表述 B"), decision)
        r3 = store.upsert(_event("chat-service", "sess-9", "表述 C"), decision)
        assert r2.entry.ref_count == 2
        assert r3.entry.ref_count == 3
        assert len(r3.entry.sources) == 3

        ready = store.list_ready_candidates(min_ref_count=3)
        assert [e.fingerprint for e in ready] == [r1.entry.fingerprint]


def test_store_rejects_non_cradle_decision(tmp_path: Path) -> None:
    decision = MazeDecision(
        tier=RuleTier.L3_PROJECT,
        routing=RoutingDecision.HOST_LOCAL,
        rule_content="本项目前端目录在 web/",
    )
    with CradleStore(tmp_path / "cradle.db") as store, pytest.raises(ValueError):
        store.upsert(_event("device-ai-agent", "sess-1", "本地目录"), decision)
