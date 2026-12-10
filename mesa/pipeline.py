"""Mesa 下半环流水线：串联 Pearl（采集过滤）-> Maze（定层路由）-> Cradle（指纹入池）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from cradle.models import CradleEntry
from cradle.store import CradleStore
from maze.analyzer import MazeAnalyzer
from maze.models import MazeDecision, RoutingDecision
from pearl.models import SignalEvent, SignalSource
from pearl.parsers import PearlCollector


class IngestStatus(StrEnum):
    """下半环单次处理的结果状态。"""

    IGNORED_EMPTY = "ignored_empty"
    FILTERED_NOISE = "filtered_noise"
    ROUTED_NON_CRADLE = "routed_non_cradle"
    CRADLE_CREATED = "cradle_created"
    CRADLE_INCREMENTED = "cradle_incremented"
    CRADLE_DEDUPLICATED = "cradle_deduplicated"


class IngestOutcome(BaseModel):
    """下半环流水线执行结果。"""

    status: IngestStatus
    event: SignalEvent | None = None
    filtered_reason: str | None = None
    decision: MazeDecision | None = None
    entry: CradleEntry | None = None


class LowerLoopPipeline:
    """事件驱动的下半环编排器（Host -> Pearl -> Maze -> Cradle）。"""

    def __init__(
        self,
        *,
        collector: PearlCollector,
        analyzer: MazeAnalyzer,
        store: CradleStore,
    ) -> None:
        self.collector = collector
        self.analyzer = analyzer
        self.store = store

    def ingest(
        self,
        *,
        source: SignalSource | str,
        host_repo: str,
        payload: str | dict[str, Any],
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestOutcome:
        collected = self.collector.collect(
            source=source,
            host_repo=host_repo,
            payload=payload,
            session_id=session_id,
            metadata=metadata,
        )
        if collected.event is None:
            if collected.filtered_reason:
                return IngestOutcome(
                    status=IngestStatus.FILTERED_NOISE,
                    filtered_reason=collected.filtered_reason,
                )
            return IngestOutcome(status=IngestStatus.IGNORED_EMPTY)

        decision = self.analyzer.analyze(collected.event)
        if decision.routing != RoutingDecision.CRADLE_CANDIDATE:
            return IngestOutcome(
                status=IngestStatus.ROUTED_NON_CRADLE,
                event=collected.event,
                decision=decision,
            )

        upserted = self.store.upsert(collected.event, decision)
        if upserted.created:
            status = IngestStatus.CRADLE_CREATED
        elif upserted.deduplicated:
            status = IngestStatus.CRADLE_DEDUPLICATED
        else:
            status = IngestStatus.CRADLE_INCREMENTED

        return IngestOutcome(
            status=status,
            event=collected.event,
            decision=decision,
            entry=upserted.entry,
        )
