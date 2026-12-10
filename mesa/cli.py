"""Mesa CLI 入口：提供下半环信号摄入（ingest）与 Cradle 候选池查询（cradle list）。"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from cradle.store import CradleStore
from maze.analyzer import MazeAnalyzer
from maze.client import LLMClient, LLMClientError, LocalHeuristicClient, OpenAICompatibleClient
from mesa.pipeline import IngestOutcome, IngestStatus, LowerLoopPipeline
from pearl.models import SignalSource
from pearl.parsers import PearlCollector


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mesa", description="Mesa 下半环：多源信号采集、定层路由与 Cradle 指纹入池")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest", help="从 Host 采集单条信号并执行 Pearl -> Maze -> Cradle")
    ingest.add_argument(
        "--source",
        required=True,
        choices=[s.value for s in SignalSource],
        help="信号来源：correction / ci_failure / review / self_check",
    )
    ingest.add_argument("--repo", required=True, help="受管子仓库标识（如 device-ai-agent）")
    ingest.add_argument("--session", default=None, help="会话或 CI Run 标识（用于同会话幂等去重）")
    payload_group = ingest.add_mutually_exclusive_group()
    payload_group.add_argument("--payload", help="信号原始文本或 JSON 字符串")
    payload_group.add_argument("--payload-file", type=Path, help="从文件读取信号载荷")
    ingest.add_argument("--db", type=Path, default=None, help="Cradle SQLite 路径（默认 ~/.mesa/cradle.db）")
    ingest.add_argument("--offline", action="store_true", help="使用离线确定性客户端（无须配置 LLM API Key）")
    ingest.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出结果")

    cradle = subparsers.add_parser("cradle", help="查看 Cradle 候选池")
    cradle_sub = cradle.add_subparsers(dest="cradle_cmd", required=True)
    cradle_list = cradle_sub.add_parser("list", help="列出 Cradle 候选条目")
    cradle_list.add_argument("--db", type=Path, default=None, help="Cradle SQLite 路径（默认 ~/.mesa/cradle.db）")
    cradle_list.add_argument("--ready-only", action="store_true", help="仅列出达到晋升阈值的候选条目")
    cradle_list.add_argument("--threshold", type=int, default=3, help="晋升阈值（默认 3）")
    cradle_list.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出")

    return parser


def _read_payload(args: argparse.Namespace) -> str:
    if args.payload is not None:
        return args.payload
    if args.payload_file is not None:
        return args.payload_file.read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise ValueError("必须通过 --payload、--payload-file 或标准输入提供信号内容")


def _format_outcome(outcome: IngestOutcome) -> str:
    if outcome.status == IngestStatus.IGNORED_EMPTY:
        return "[Pearl] 忽略空载荷或成功退出事件，未进入后续流程。"
    if outcome.status == IngestStatus.FILTERED_NOISE:
        return f"[Pearl] 已前置过滤瞬时噪音：{outcome.filtered_reason}"
    if outcome.status == IngestStatus.ROUTED_NON_CRADLE:
        assert outcome.decision is not None
        return (
            f"[Maze] tier={outcome.decision.tier.value} carrier={outcome.decision.carrier.value} "
            f"routing={outcome.decision.routing.value}（未写入 Cradle）"
        )
    assert outcome.entry is not None
    short_fp = outcome.entry.fingerprint[:12]
    action = {
        IngestStatus.CRADLE_CREATED: "新建候选",
        IngestStatus.CRADLE_INCREMENTED: "合并并累加引用计数",
        IngestStatus.CRADLE_DEDUPLICATED: "同会话幂等命中（未重复累加）",
    }[outcome.status]
    return (
        f"[Cradle] {action}：fp={short_fp} tier={outcome.entry.tier.value} "
        f"key={outcome.entry.canonical_key.domain}:{outcome.entry.canonical_key.constraint} "
        f"ref_count={outcome.entry.ref_count}"
    )


def _handle_ingest(args: argparse.Namespace, llm_client: LLMClient | None) -> int:
    payload = _read_payload(args)
    client: LLMClient = llm_client or (LocalHeuristicClient() if args.offline else OpenAICompatibleClient())
    with CradleStore(args.db) as store:
        pipeline = LowerLoopPipeline(
            collector=PearlCollector(),
            analyzer=MazeAnalyzer(client),
            store=store,
        )
        outcome = pipeline.ingest(
            source=args.source,
            host_repo=args.repo,
            payload=payload,
            session_id=args.session,
        )

    if args.as_json:
        print(outcome.model_dump_json(indent=2))
    else:
        print(_format_outcome(outcome))
    return 0


def _handle_cradle_list(args: argparse.Namespace) -> int:
    with CradleStore(args.db) as store:
        entries = store.list_ready_candidates(min_ref_count=args.threshold) if args.ready_only else store.list_entries()
    if args.as_json:
        print(json.dumps([e.model_dump(mode="json") for e in entries], ensure_ascii=False, indent=2))
        return 0
    if not entries:
        print("Cradle 候选池为空。")
        return 0
    for entry in entries:
        print(
            f"{entry.fingerprint[:12]}  [{entry.tier.value}/{entry.carrier.value}]  "
            f"refs={entry.ref_count}  gen={entry.generation}  lfu={entry.lfu_score:.2f}  "
            f"{entry.canonical_key.domain}:{entry.canonical_key.constraint}  |  {entry.rule_content}"
        )
    return 0


def main(argv: Sequence[str] | None = None, *, llm_client: LLMClient | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "ingest":
            return _handle_ingest(args, llm_client)
        if args.command == "cradle" and args.cradle_cmd == "list":
            return _handle_cradle_list(args)
        parser.error(f"未知子命令：{args.command}")
    except (ValueError, OSError, LLMClientError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
