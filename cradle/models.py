"""Cradle 数据模型：候选规则条目、来源记录与确定性指纹计算。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from pydantic import BaseModel, Field

from maze.models import CanonicalKey, RuleCarrier, RuleTier
from pearl.models import SignalSource


def compute_fingerprint(
    tier: RuleTier | str,
    carrier: RuleCarrier | str,
    canonical_key: CanonicalKey | tuple[str, str],
) -> str:
    """基于 tier + carrier + canonical_key 生成确定性 SHA-256 指纹。"""
    tier_val = RuleTier(tier).value
    carrier_val = RuleCarrier(carrier).value
    key = canonical_key if isinstance(canonical_key, CanonicalKey) else CanonicalKey.model_validate(canonical_key)
    raw = f"{tier_val}|{carrier_val}|{key.domain}|{key.constraint}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SourceRecord(BaseModel):
    """触发候选规则的单次脱敏来源记录。"""

    host_repo: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    source: SignalSource
    event_id: str = Field(min_length=1)
    summary: str = ""
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CradleEntry(BaseModel):
    """Cradle 候选池中的单条去重规则记录（为 Forge 预留计数、分代与 LFU 字段）。"""

    fingerprint: str = Field(min_length=1)
    tier: RuleTier
    carrier: RuleCarrier = RuleCarrier.RULE
    canonical_key: CanonicalKey
    rule_content: str = Field(min_length=1)
    sources: list[SourceRecord] = Field(default_factory=list)
    ref_count: int = Field(default=1, ge=1)
    generation: int = Field(default=0, ge=0)
    lfu_score: float = Field(default=1.0, ge=0.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UpsertResult(BaseModel):
    """CradleStore.upsert 的结构化返回结果。"""

    entry: CradleEntry
    created: bool
    incremented: bool
    deduplicated: bool
