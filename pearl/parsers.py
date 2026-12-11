"""Pearl 输入解析器：适配 Claude Code / Codex Stop hook、pytest/CI 日志、review 与自检输出。"""

from __future__ import annotations

import json
import re
from typing import Any

from pearl.filter import check_transient_noise
from pearl.models import CollectResult, SignalEvent, SignalSource

PYTEST_FAILED_RE = re.compile(r"^FAILED\s+([^\s:]+)(?:::[^\s]+)?(?:\s+-\s+(.*))?$", re.MULTILINE)
PYTEST_ERROR_LINE_RE = re.compile(r"^E\s+(.+)$", re.MULTILINE)
FILE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_./-]+\.(?:py|go|ts|tsx|js|jsx|vue|rs|java|yml|yaml|toml|md))\b"
)


def _decode_payload(payload: str | dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """若 payload 为 JSON 对象字符串或字典，返回 (dict, 原始文本)；否则返回 (None, 文本)。"""
    if isinstance(payload, dict):
        return payload, json.dumps(payload, ensure_ascii=False)
    text = payload.strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return None, text
        if isinstance(parsed, dict):
            return parsed, text
    return None, text


def _extract_paths(text: str, extra: list[str] | None = None) -> list[str]:
    paths: list[str] = list(extra or [])
    for match in FILE_PATH_RE.finditer(text):
        candidate = match.group(1)
        if candidate not in paths:
            paths.append(candidate)
    return paths


def parse_stop_hook(
    payload: str | dict[str, Any],
    host_repo: str,
    session_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SignalEvent | None:
    """解析 Claude Code / Codex Stop hook 输入，提取人工纠正信号。"""
    data, raw_text = _decode_payload(payload)
    meta = dict(metadata or {})

    if data is not None:
        # 防止 hook 触发自身造成递归死循环
        if data.get("stop_hook_active") is True:
            return None

        resolved_session = session_id or str(data.get("session_id") or data.get("thread_id") or "").strip() or "default"
        parts: list[str] = []
        for key in ("correction", "user_prompt", "feedback", "prompt", "reason", "message"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        if not parts:
            assistant_msg = data.get("last_assistant_message") or data.get("output")
            if isinstance(assistant_msg, str) and assistant_msg.strip():
                parts.append(assistant_msg.strip())

        content = "\n".join(parts).strip()
        if not content:
            return None

        for meta_key in ("hook_event_name", "cwd", "transcript_path", "tool"):
            if data.get(meta_key) is not None:
                meta.setdefault(meta_key, data[meta_key])
        extra_paths = data.get("file_paths") if isinstance(data.get("file_paths"), list) else []
        summary = str(data.get("summary") or "").strip()
        return SignalEvent(
            source=SignalSource.CORRECTION,
            host_repo=host_repo,
            session_id=resolved_session,
            raw_content=content,
            summary=summary,
            file_paths=_extract_paths(content, extra_paths),
            metadata=meta,
        )

    if not raw_text:
        return None
    return SignalEvent(
        source=SignalSource.CORRECTION,
        host_repo=host_repo,
        session_id=session_id or "default",
        raw_content=raw_text,
        file_paths=_extract_paths(raw_text),
        metadata=meta,
    )


def parse_ci_log(
    payload: str | dict[str, Any],
    host_repo: str,
    session_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SignalEvent | None:
    """解析 pytest / CI 退出日志，提取失败用例、错误摘要与涉及文件路径。"""
    data, raw_text = _decode_payload(payload)
    meta = dict(metadata or {})
    exit_code: int | None = None

    if data is not None:
        if data.get("exit_code") is not None:
            exit_code = int(data["exit_code"])
            if exit_code == 0:
                return None
        resolved_session = session_id or str(data.get("session_id") or data.get("run_id") or "").strip() or "default"
        log_chunks = [
            str(data[k]).strip()
            for k in ("log", "stderr", "stdout", "output", "message")
            if isinstance(data.get(k), str) and data[k].strip()
        ]
        log_text = "\n".join(log_chunks).strip()
        if not log_text:
            return None
        for meta_key in ("workflow", "job", "step", "run_id", "command"):
            if data.get(meta_key) is not None:
                meta.setdefault(meta_key, data[meta_key])
    else:
        resolved_session = session_id or "default"
        log_text = raw_text
        if not log_text:
            return None

    failed_matches = PYTEST_FAILED_RE.findall(log_text)
    error_lines = PYTEST_ERROR_LINE_RE.findall(log_text)
    failed_files = [path for path, _ in failed_matches]
    if failed_matches:
        first_path, first_detail = failed_matches[0]
        summary = f"FAILED {first_path}" + (f": {first_detail}" if first_detail else "")
        meta.setdefault("failed_count", len(failed_matches))
    elif error_lines:
        summary = error_lines[0].strip()
    else:
        summary = ""

    return SignalEvent(
        source=SignalSource.CI_FAILURE,
        host_repo=host_repo,
        session_id=resolved_session,
        raw_content=log_text,
        summary=summary,
        file_paths=_extract_paths(log_text, failed_files),
        exit_code=exit_code,
        metadata=meta,
    )


def parse_review(
    payload: str | dict[str, Any],
    host_repo: str,
    session_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SignalEvent | None:
    """解析代码审查意见（PR review 评论或结构化 JSON）。"""
    data, raw_text = _decode_payload(payload)
    meta = dict(metadata or {})

    if data is not None:
        resolved_session = (
            session_id
            or str(data.get("session_id") or (f"pr-{data['pr_number']}" if data.get("pr_number") else "")).strip()
            or "default"
        )
        content = next(
            (str(data[k]).strip() for k in ("comment", "body", "message", "review") if str(data.get(k) or "").strip()),
            "",
        )
        if not content:
            return None
        extra_paths = []
        if data.get("path"):
            extra_paths.append(str(data["path"]))
        if isinstance(data.get("file_paths"), list):
            extra_paths.extend(str(p) for p in data["file_paths"])
        for meta_key in ("pr_number", "reviewer", "severity", "line"):
            if data.get(meta_key) is not None:
                meta.setdefault(meta_key, data[meta_key])
        return SignalEvent(
            source=SignalSource.REVIEW,
            host_repo=host_repo,
            session_id=resolved_session,
            raw_content=content,
            summary=str(data.get("summary") or "").strip(),
            file_paths=_extract_paths(content, extra_paths),
            metadata=meta,
        )

    if not raw_text:
        return None
    return SignalEvent(
        source=SignalSource.REVIEW,
        host_repo=host_repo,
        session_id=session_id or "default",
        raw_content=raw_text,
        file_paths=_extract_paths(raw_text),
        metadata=meta,
    )


def parse_self_check(
    payload: str | dict[str, Any],
    host_repo: str,
    session_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SignalEvent | None:
    """解析 Agent 自检异常输出。"""
    data, raw_text = _decode_payload(payload)
    meta = dict(metadata or {})

    if data is not None:
        resolved_session = session_id or str(data.get("session_id") or "").strip() or "default"
        content = next(
            (
                str(data[k]).strip()
                for k in ("finding", "issue", "error", "message", "detail")
                if str(data.get(k) or "").strip()
            ),
            "",
        )
        if not content:
            return None
        extra_paths = data.get("file_paths") if isinstance(data.get("file_paths"), list) else []
        for meta_key in ("check_name", "rule_id", "severity"):
            if data.get(meta_key) is not None:
                meta.setdefault(meta_key, data[meta_key])
        return SignalEvent(
            source=SignalSource.SELF_CHECK,
            host_repo=host_repo,
            session_id=resolved_session,
            raw_content=content,
            summary=str(data.get("summary") or "").strip(),
            file_paths=_extract_paths(content, extra_paths),
            metadata=meta,
        )

    if not raw_text:
        return None
    return SignalEvent(
        source=SignalSource.SELF_CHECK,
        host_repo=host_repo,
        session_id=session_id or "default",
        raw_content=raw_text,
        file_paths=_extract_paths(raw_text),
        metadata=meta,
    )


PARSERS = {
    SignalSource.CORRECTION: parse_stop_hook,
    SignalSource.CI_FAILURE: parse_ci_log,
    SignalSource.REVIEW: parse_review,
    SignalSource.SELF_CHECK: parse_self_check,
}


class PearlCollector:
    """Pearl 多源信号采集器：解析输入并执行瞬时噪音前置过滤。"""

    def collect(
        self,
        source: SignalSource | str,
        host_repo: str,
        payload: str | dict[str, Any],
        *,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CollectResult:
        src = SignalSource(source)
        event = PARSERS[src](payload, host_repo=host_repo, session_id=session_id, metadata=metadata)
        if event is None:
            return CollectResult(event=None, filtered_reason=None)

        noise = check_transient_noise(event)
        if noise.is_noise:
            return CollectResult(event=None, filtered_reason=noise.reason)
        return CollectResult(event=event, filtered_reason=None)
