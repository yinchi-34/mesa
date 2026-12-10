"""Maze 数据模型：定义四层规则层级、载体类型、分流去向与标准化指纹键。"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

NON_SLUG_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")


def normalize_key_token(value: str) -> str:
    """将领域或约束标识归一化为小写连字符形式，确保指纹确定性。"""
    cleaned = NON_SLUG_RE.sub("-", value.strip().lower()).strip("-")
    if not cleaned:
        raise ValueError("canonical_key 标识不能为空")
    return cleaned


class RuleTier(StrEnum):
    """AGENTS.md 四层规则层级。"""

    L1_GLOBAL = "L1_GLOBAL"
    L2_STACK = "L2_STACK"
    L3_PROJECT = "L3_PROJECT"
    L4_LOCAL = "L4_LOCAL"


CROSS_PROJECT_TIERS = frozenset({RuleTier.L1_GLOBAL, RuleTier.L2_STACK})
LOCAL_ONLY_TIERS = frozenset({RuleTier.L3_PROJECT, RuleTier.L4_LOCAL})


class RuleCarrier(StrEnum):
    """规则在 Mesa 中的承载形态。"""

    RULE = "rule"
    SKILL = "skill"


class RoutingDecision(StrEnum):
    """信号触发后的改动去向。"""

    CODE_FIX_ONLY = "CODE_FIX_ONLY"
    HOST_LOCAL = "HOST_LOCAL"
    CRADLE_CANDIDATE = "CRADLE_CANDIDATE"


class CanonicalKey(BaseModel):
    """标准化的 (领域, 约束) 标识元组，用于生成确定性指纹。"""

    domain: str
    constraint: str

    @model_validator(mode="before")
    @classmethod
    def _accept_sequence(cls, value: Any) -> Any:
        if isinstance(value, tuple | list) and len(value) == 2:
            return {"domain": value[0], "constraint": value[1]}
        return value

    @field_validator("domain", "constraint")
    @classmethod
    def _normalize_fields(cls, value: str) -> str:
        return normalize_key_token(value)

    def as_tuple(self) -> tuple[str, str]:
        return (self.domain, self.constraint)


class MazeDecision(BaseModel):
    """Maze 对单条 SignalEvent 的结构化定层与去向判定结果。"""

    tier: RuleTier
    carrier: RuleCarrier = RuleCarrier.RULE
    routing: RoutingDecision
    canonical_key: CanonicalKey | None = None
    rule_content: str = ""
    rationale: str = ""

    @field_validator("rule_content", "rationale", mode="before")
    @classmethod
    def _strip_optional_text(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @model_validator(mode="after")
    def _validate_routing_invariants(self) -> MazeDecision:
        if self.routing == RoutingDecision.CRADLE_CANDIDATE:
            if self.tier not in CROSS_PROJECT_TIERS:
                raise ValueError(f"{self.tier.value} 属于子仓库本地层级，不得路由为 CRADLE_CANDIDATE")
            if self.canonical_key is None:
                raise ValueError("routing 为 CRADLE_CANDIDATE 时必须提供 canonical_key")
            if not self.rule_content:
                raise ValueError("routing 为 CRADLE_CANDIDATE 时必须提供 rule_content")
        return self
