"""Pearl 单元测试：多源解析器与瞬时环境噪音前置过滤器。"""

from __future__ import annotations

import json

import pytest

from pearl import (
    PearlCollector,
    SignalEvent,
    SignalSource,
    check_transient_noise,
    parse_ci_log,
    parse_review,
    parse_self_check,
    parse_stop_hook,
)


@pytest.mark.parametrize(
    ("payload", "expected_reason"),
    [
        (
            "requests.exceptions.ReadTimeout: HTTPSConnectionPool(host='api.example.com'): Read timed out.",
            "transient:network_timeout",
        ),
        ("Error: connect ETIMEDOUT 10.0.0.1:443", "transient:network_timeout"),
        ("HTTP/1.1 429 Too Many Requests - API rate limit exceeded", "transient:http_transient_status"),
        ("urllib.error.HTTPError: HTTP 502 Bad Gateway", "transient:http_transient_status"),
        ("OSError: [Errno 98] Address already in use (port 8000)", "transient:port_in_use"),
        ("listen tcp :5432: bind: address already in use", "transient:port_in_use"),
        ("连接超时，请稍后重试", "transient:network_timeout"),
        ("端口被占用，启动服务失败", "transient:port_in_use"),
        ("OSError: [Errno 28] No space left on device", "transient:runner_environment"),
    ],
)
def test_transient_noise_is_filtered(payload: str, expected_reason: str) -> None:
    collector = PearlCollector()
    result = collector.collect(
        source=SignalSource.CI_FAILURE,
        host_repo="device-ai-agent",
        payload=payload,
        session_id="run-101",
    )
    assert result.event is None
    assert result.filtered_reason == expected_reason


def test_real_engineering_signal_passes_noise_filter() -> None:
    event = SignalEvent(
        source=SignalSource.REVIEW,
        host_repo="device-ai-agent",
        session_id="pr-42",
        raw_content="在异步 FastAPI 路由中不得调用阻塞式 time.sleep，请改用 asyncio.sleep。",
    )
    check = check_transient_noise(event)
    assert check.is_noise is False
    assert check.reason is None


def test_parse_stop_hook_claude_json() -> None:
    raw = json.dumps(
        {
            "hook_event_name": "Stop",
            "session_id": "sess-abc",
            "stop_hook_active": False,
            "user_prompt": "不要直接修改已有测试文件 tests/test_auth.py，先说明原因。",
            "cwd": "/workspace/device-ai-agent",
        }
    )
    event = parse_stop_hook(raw, host_repo="device-ai-agent")
    assert event is not None
    assert event.source == SignalSource.CORRECTION
    assert event.session_id == "sess-abc"
    assert "tests/test_auth.py" in event.file_paths
    assert event.metadata["hook_event_name"] == "Stop"


def test_parse_stop_hook_ignores_recursive_active_flag() -> None:
    raw = json.dumps({"stop_hook_active": True, "user_prompt": "ignore me"})
    assert parse_stop_hook(raw, host_repo="device-ai-agent") is None


def test_parse_ci_log_extracts_pytest_failure_summary_and_paths() -> None:
    log = """
============================= FAILURES =============================
___________________ test_stream_disconnect _________________________
server/api/chat.py:42: in stream_reply
    time.sleep(5)
E   AssertionError: event loop blocked during streaming
FAILED tests/test_chat.py::test_stream_disconnect - AssertionError: event loop blocked
"""
    event = parse_ci_log(log, host_repo="device-ai-agent", session_id="ci-99")
    assert event is not None
    assert event.source == SignalSource.CI_FAILURE
    assert event.session_id == "ci-99"
    assert event.summary.startswith("FAILED tests/test_chat.py")
    assert "tests/test_chat.py" in event.file_paths
    assert "server/api/chat.py" in event.file_paths


def test_parse_ci_log_ignores_zero_exit_code() -> None:
    payload = {"exit_code": 0, "stdout": "10 passed in 0.2s"}
    assert parse_ci_log(payload, host_repo="device-ai-agent") is None


def test_parse_review_and_self_check_json() -> None:
    review_event = parse_review(
        {"pr_number": 18, "path": "server/db.py", "comment": "数据库写入必须包裹在显式事务内。"},
        host_repo="device-ai-agent",
    )
    assert review_event is not None
    assert review_event.source == SignalSource.REVIEW
    assert review_event.session_id == "pr-18"
    assert "server/db.py" in review_event.file_paths

    self_event = parse_self_check(
        {"session_id": "chk-7", "check_name": "ruff", "finding": "未使用的导入需在提交前清理。"},
        host_repo="device-ai-agent",
    )
    assert self_event is not None
    assert self_event.source == SignalSource.SELF_CHECK
    assert self_event.session_id == "chk-7"
    assert self_event.metadata["check_name"] == "ruff"
