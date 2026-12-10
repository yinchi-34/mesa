"""Maze LLM 调用封装：定义可注入客户端协议、OpenAI 兼容标准库客户端与离线演示客户端。"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Protocol


class LLMClientError(RuntimeError):
    """LLM 调用或响应解析失败时抛出的明确异常。"""


class LLMClient(Protocol):
    """Maze 依赖的最小 LLM 客户端协议，便于单元测试注入 Mock 实现。"""

    def complete_json(self, system_prompt: str, user_prompt: str) -> str | dict[str, Any]:
        """根据系统与用户提示词返回 JSON 字符串或已解析字典。"""
        ...


class OpenAICompatibleClient:
    """基于 Python 标准库 urllib 的轻量 OpenAI 兼容 JSON 客户端。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key or os.environ.get("MESA_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        self.base_url = (base_url or os.environ.get("MESA_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = model or os.environ.get("MESA_LLM_MODEL") or "gpt-4o-mini"
        self.timeout = timeout

    def complete_json(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise LLMClientError("未配置 MESA_LLM_API_KEY 或 OPENAI_API_KEY，无法调用在线 LLM")

        endpoint = f"{self.base_url}/chat/completions"
        body = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise LLMClientError(f"LLM 请求失败：{exc}") from exc

        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMClientError(f"LLM 响应缺少 choices[0].message.content：{data}") from exc


LOCAL_PROJECT_HINTS = re.compile(
    r"(?i)(?:本仓库|本项目|当前项目|当前仓库|仅限本地|local\s+only|this\s+repo|this\s+project|device-ai-agent|docs/api-index)"
)
SKILL_HINTS = re.compile(r"(?i)(?:\bskill\b|技能|工作流步骤|checklist|审查清单)")
STACK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("python-pytest", re.compile(r"(?i)\b(?:pytest|conftest|asyncio|fastapi|pydantic|ruff|uv)\b")),
    ("go-lang", re.compile(r"(?i)\b(?:golang|gofmt|golangci|goroutine|go\s+test)\b")),
    ("typescript-web", re.compile(r"(?i)\b(?:typescript|vitest|vue|eslint|pnpm|react)\b")),
)


class LocalHeuristicClient:
    """确定性离线启发式客户端，仅供 CLI `--offline` 演示使用。"""

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        _ = system_prompt
        payload_match = re.search(r"raw_content:\s*(.*)", user_prompt, re.S)
        text = payload_match.group(1).strip() if payload_match else user_prompt.strip()
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), text)[:160]
        carrier = "skill" if SKILL_HINTS.search(text) else "rule"

        if LOCAL_PROJECT_HINTS.search(text):
            return {
                "tier": "L3_PROJECT",
                "carrier": carrier,
                "routing": "HOST_LOCAL",
                "canonical_key": None,
                "rule_content": first_line,
                "rationale": "命中项目局部特征，保留于受管子仓库本地。",
            }

        for domain, pattern in STACK_PATTERNS:
            if pattern.search(text):
                constraint = _derive_constraint_slug(first_line)
                return {
                    "tier": "L2_STACK",
                    "carrier": carrier,
                    "routing": "CRADLE_CANDIDATE",
                    "canonical_key": {"domain": domain, "constraint": constraint},
                    "rule_content": first_line,
                    "rationale": f"命中技术栈特征（{domain}），送入 Cradle 候选池。",
                }

        return {
            "tier": "L1_GLOBAL",
            "carrier": carrier,
            "routing": "CRADLE_CANDIDATE",
            "canonical_key": {"domain": "general-engineering", "constraint": _derive_constraint_slug(first_line)},
            "rule_content": first_line,
            "rationale": "归入 L1 通用工程原则候选，送入 Cradle 候选池。",
        }


def _derive_constraint_slug(text: str) -> str:
    tokens = re.findall(r"[a-z0-9\u4e00-\u9fff]+", text.lower())
    return "-".join(tokens[:6]) or "general-constraint"
