"""Cradle SQLite 存储层：跨本地受管仓库共享候选池，按指纹与会话实现幂等去重。"""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType

from cradle.models import CradleEntry, SourceRecord, UpsertResult, compute_fingerprint
from maze.models import CROSS_PROJECT_TIERS, CanonicalKey, MazeDecision, RoutingDecision, RuleCarrier, RuleTier
from pearl.models import SignalEvent, SignalSource

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS cradle_entries (
    fingerprint          TEXT    PRIMARY KEY,
    tier                 TEXT    NOT NULL,
    carrier              TEXT    NOT NULL,
    canonical_domain     TEXT    NOT NULL,
    canonical_constraint TEXT    NOT NULL,
    rule_content         TEXT    NOT NULL,
    ref_count            INTEGER NOT NULL DEFAULT 1,
    generation           INTEGER NOT NULL DEFAULT 0,
    lfu_score            REAL    NOT NULL DEFAULT 1.0,
    created_at           TEXT    NOT NULL,
    updated_at           TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS cradle_sources (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT    NOT NULL REFERENCES cradle_entries(fingerprint) ON DELETE CASCADE,
    host_repo   TEXT    NOT NULL,
    session_id  TEXT    NOT NULL,
    source      TEXT    NOT NULL,
    event_id    TEXT    NOT NULL,
    summary     TEXT    NOT NULL,
    observed_at TEXT    NOT NULL,
    UNIQUE(fingerprint, host_repo, session_id)
);

CREATE INDEX IF NOT EXISTS idx_cradle_entries_ref_count
    ON cradle_entries(ref_count DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_cradle_sources_fingerprint
    ON cradle_sources(fingerprint, observed_at ASC);
"""


def default_cradle_db_path() -> Path:
    """按任务一决策返回本机全局状态库路径：优先 MESA_CRADLE_DB，其次 $MESA_HOME/cradle.db，默认 ~/.mesa/cradle.db。"""
    if explicit := os.environ.get("MESA_CRADLE_DB"):
        return Path(explicit).expanduser()
    if mesa_home := os.environ.get("MESA_HOME"):
        return Path(mesa_home).expanduser() / "cradle.db"
    return Path.home() / ".mesa" / "cradle.db"


class CradleStore:
    """基于 SQLite 的 Cradle 候选规则存储引擎。"""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path).expanduser() if db_path is not None else default_cradle_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        self._configure_connection()

    def _configure_connection(self) -> None:
        # WAL 模式 + busy_timeout 支持多仓库/多 worktree 并行会话并发写入。
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self._conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> CradleStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def get(self, fingerprint: str) -> CradleEntry | None:
        """按确定性指纹检索单条候选规则及全部来源记录。"""
        row = self._conn.execute(
            "SELECT * FROM cradle_entries WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        if row is None:
            return None
        return self._hydrate_entry(row)

    def upsert(self, event: SignalEvent, decision: MazeDecision) -> UpsertResult:
        """将通过 Maze 审核的候选规则按指纹幂等入池。"""
        if decision.routing != RoutingDecision.CRADLE_CANDIDATE:
            raise ValueError(f"仅 CRADLE_CANDIDATE 允许写入 Cradle，收到：{decision.routing.value}")
        if decision.tier not in CROSS_PROJECT_TIERS:
            raise ValueError(f"仅 L1_GLOBAL / L2_STACK 允许写入 Cradle，收到：{decision.tier.value}")
        if decision.canonical_key is None:
            raise ValueError("写入 Cradle 必须提供 canonical_key")

        fingerprint = compute_fingerprint(decision.tier, decision.carrier, decision.canonical_key)
        now = datetime.now(UTC).isoformat()
        observed_at = event.occurred_at.astimezone(UTC).isoformat()

        with self._conn:
            existing = self._conn.execute(
                "SELECT fingerprint FROM cradle_entries WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()

            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO cradle_entries (
                        fingerprint, tier, carrier, canonical_domain, canonical_constraint,
                        rule_content, ref_count, generation, lfu_score, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 1.0, ?, ?)
                    """,
                    (
                        fingerprint,
                        decision.tier.value,
                        decision.carrier.value,
                        decision.canonical_key.domain,
                        decision.canonical_key.constraint,
                        decision.rule_content,
                        now,
                        now,
                    ),
                )
                self._conn.execute(
                    """
                    INSERT INTO cradle_sources (
                        fingerprint, host_repo, session_id, source, event_id, summary, observed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fingerprint,
                        event.host_repo,
                        event.session_id,
                        event.source.value,
                        event.event_id,
                        event.summary,
                        observed_at,
                    ),
                )
                entry = self.get(fingerprint)
                assert entry is not None
                return UpsertResult(entry=entry, created=True, incremented=True, deduplicated=False)

            # 同一 (fingerprint, host_repo, session_id) 重复触发时保持幂等，不重复累加 ref_count。
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO cradle_sources (
                    fingerprint, host_repo, session_id, source, event_id, summary, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fingerprint,
                    event.host_repo,
                    event.session_id,
                    event.source.value,
                    event.event_id,
                    event.summary,
                    observed_at,
                ),
            )
            if cursor.rowcount == 0:
                entry = self.get(fingerprint)
                assert entry is not None
                return UpsertResult(entry=entry, created=False, incremented=False, deduplicated=True)

            self._conn.execute(
                """
                UPDATE cradle_entries
                   SET ref_count = ref_count + 1,
                       lfu_score = lfu_score + 1.0,
                       updated_at = ?
                 WHERE fingerprint = ?
                """,
                (now, fingerprint),
            )

        entry = self.get(fingerprint)
        assert entry is not None
        return UpsertResult(entry=entry, created=False, incremented=True, deduplicated=False)

    def list_entries(self) -> list[CradleEntry]:
        """列出候选池中全部条目，按引用计数与更新时间降序排列。"""
        rows = self._conn.execute("SELECT * FROM cradle_entries ORDER BY ref_count DESC, updated_at DESC").fetchall()
        return [self._hydrate_entry(row) for row in rows]

    def list_ready_candidates(self, min_ref_count: int = 3) -> list[CradleEntry]:
        """查询引用计数达到晋升阈值（默认 >= 3）的候选条目，供任务三 Forge 调用。"""
        rows = self._conn.execute(
            """
            SELECT * FROM cradle_entries
             WHERE ref_count >= ?
             ORDER BY ref_count DESC, lfu_score DESC, updated_at DESC
            """,
            (min_ref_count,),
        ).fetchall()
        return [self._hydrate_entry(row) for row in rows]

    def _hydrate_entry(self, row: sqlite3.Row) -> CradleEntry:
        source_rows = self._conn.execute(
            """
            SELECT host_repo, session_id, source, event_id, summary, observed_at
              FROM cradle_sources
             WHERE fingerprint = ?
             ORDER BY id ASC
            """,
            (row["fingerprint"],),
        ).fetchall()
        sources = [
            SourceRecord(
                host_repo=s["host_repo"],
                session_id=s["session_id"],
                source=SignalSource(s["source"]),
                event_id=s["event_id"],
                summary=s["summary"],
                observed_at=datetime.fromisoformat(s["observed_at"]),
            )
            for s in source_rows
        ]
        return CradleEntry(
            fingerprint=row["fingerprint"],
            tier=RuleTier(row["tier"]),
            carrier=RuleCarrier(row["carrier"]),
            canonical_key=CanonicalKey(domain=row["canonical_domain"], constraint=row["canonical_constraint"]),
            rule_content=row["rule_content"],
            sources=sources,
            ref_count=row["ref_count"],
            generation=row["generation"],
            lfu_score=row["lfu_score"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
