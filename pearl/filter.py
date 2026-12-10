"""Pearl 前置噪音过滤器：拦截无法沉淀为工程规则的瞬时环境故障。"""

from __future__ import annotations

import re

from pearl.models import NoiseCheckResult, SignalEvent

# 仅匹配运行时瞬时环境故障特征，避免误伤讨论超时配置或重试策略的正常评审规则。
TRANSIENT_NOISE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "network_timeout",
        re.compile(
            r"(?i)(?:"
            r"\b(?:ReadTimeout|ConnectTimeout|ConnectionTimeout|TimeoutError|ETIMEDOUT|socket\.timeout)\b"
            r"|connection\s+timed\s+out"
            r"|read\s+timed\s+out"
            r"|ssl\s+handshake\s+timed\s+out"
            r"|upstream\s+request\s+timeout"
            r"|网络超时|连接超时|请求超时"
            r")"
        ),
    ),
    (
        "network_connection",
        re.compile(
            r"(?i)(?:"
            r"\b(?:ConnectionResetError|ConnectionRefusedError|ECONNRESET|ECONNREFUSED|ENOTFOUND)\b"
            r"|connection\s+reset\s+by\s+peer"
            r"|temporary\s+failure\s+in\s+name\s+resolution"
            r"|name\s+or\s+service\s+not\s+known"
            r"|network\s+is\s+unreachable"
            r"|failed\s+to\s+establish\s+a\s+new\s+connection"
            r"|dns\s+(?:lookup|resolution)\s+failed"
            r")"
        ),
    ),
    (
        "http_transient_status",
        re.compile(
            r"(?i)(?:"
            r"\bHTTP(?:/[\d.]+)?\s*(?:status(?:\s+code)?\s*)?(?:429|502|503|504)\b"
            r"|\b429\s+Too\s+Many\s+Requests\b"
            r"|\b502\s+Bad\s+Gateway\b"
            r"|\b503\s+Service\s+Unavailable\b"
            r"|\b504\s+Gateway\s+Timeout\b"
            r"|(?:api\s+)?rate\s+limit\s+exceeded"
            r"|服务暂时不可用|网关超时"
            r")"
        ),
    ),
    (
        "port_in_use",
        re.compile(
            r"(?i)(?:"
            r"address\s+already\s+in\s+use"
            r"|\bEADDRINUSE\b"
            r"|port\s+\d+\s+is\s+already\s+(?:in\s+use|allocated)"
            r"|bind:\s+address\s+already\s+in\s+use"
            r"|端口(?:已被|被)?占用"
            r")"
        ),
    ),
    (
        "runner_environment",
        re.compile(
            r"(?i)(?:"
            r"no\s+space\s+left\s+on\s+device"
            r"|\bENOSPC\b"
            r"|the\s+hosted\s+runner:.*lost\s+communication"
            r"|runner\s+lost\s+communication"
            r"|\bOOMKilled\b"
            r")"
        ),
    ),
)


def check_transient_noise(event: SignalEvent) -> NoiseCheckResult:
    """检查事件是否为纯瞬时环境/基础设施噪音。"""
    text = f"{event.summary}\n{event.raw_content}"
    for reason, pattern in TRANSIENT_NOISE_PATTERNS:
        if pattern.search(text):
            return NoiseCheckResult(is_noise=True, reason=f"transient:{reason}")
    return NoiseCheckResult(is_noise=False)


def filter_signal(event: SignalEvent) -> SignalEvent | None:
    """若事件命中瞬时噪音规则则返回 None，否则原样返回。"""
    if check_transient_noise(event).is_noise:
        return None
    return event
