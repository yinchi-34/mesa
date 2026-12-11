"""Pearl 数据模型：统一定义来自受管子仓库的多源摩擦信号。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


class SignalSource(StrEnum):
    """Pearl 支持的四类开发摩擦信号来源。"""

    CORRECTION = "correction"
    CI_FAILURE = "ci_failure"
    REVIEW = "review"
    SELF_CHECK = "self_check"


class SignalEvent(BaseModel):
    """标准化的多源信号事件。"""

    event_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:16])
    source: SignalSource
    host_repo: str = Field(min_length=1)
    session_id: str = Field(default="default", min_length=1)
    raw_content: str = Field(min_length=1)
    summary: str = ""
    file_paths: list[str] = Field(default_factory=list)
    exit_code: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("host_repo", "session_id", "raw_content", mode="before")
    @classmethod
    def _strip_required_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("file_paths", mode="before")
    @classmethod
    def _dedupe_paths(cls, value: Any) -> list[str]:
        if not value:
            return []
        seen: list[str] = []
        for item in value:
            cleaned = str(item).strip().replace("\\", "/")
            if cleaned and cleaned not in seen:
                seen.append(cleaned)
        return seen

    @model_validator(mode="after")
    def _fill_summary_if_empty(self) -> SignalEvent:
        if not self.summary.strip():
            first_line = next((line.strip() for line in self.raw_content.splitlines() if line.strip()), "")
            self.summary = first_line[:200]
        else:
            self.summary = self.summary.strip()[:200]
        return self


class NoiseCheckResult(BaseModel):
    """前置噪音过滤判定结果。"""

    is_noise: bool
    reason: str | None = None


class CollectResult(BaseModel):
    """Pearl 单次采集与过滤的结果封装。"""

    event: SignalEvent | None = None
    filtered_reason: str | None = None
