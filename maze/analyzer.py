"""Maze 信号定层与本地改动分流器。"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from maze.client import LLMClient, LLMClientError
from maze.models import (
    LOCAL_ONLY_TIERS,
    MazeDecision,
    RoutingDecision,
    RuleTier,
)
from pearl.models import SignalEvent

CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)

SYSTEM_PROMPT = """你是 Mesa 经验闭环中的 Maze 信号定层与路由分析器。
请根据输入的开发摩擦信号（SignalEvent），严格输出一个 JSON 对象，不得包含多余文本。

规则层级（tier）定义：
- L1_GLOBAL：跨语言、跨仓库通用的工程原则（Git 纪律、错误处理、安全、协作规范）。
- L2_STACK：特定语言、框架或工具链的技术栈规则（Python/FastAPI/pytest、Go、TypeScript/Vue 等）。
- L3_PROJECT：仅适用于当前子仓库架构、业务模块或目录约定的项目级规则。
- L4_LOCAL：仅适用于个人本地环境或临时偏好的本地规则。

载体类型（carrier）：
- rule：沉淀到 AGENTS.md 或检查清单的约束条款。
- skill：需要多步骤执行流程的通用技能。

改动去向（routing）：
- CODE_FIX_ONLY：一次性代码缺陷，无须抽象为规则。
- HOST_LOCAL：仅应留存在当前受管子仓库本地（L3_PROJECT / L4_LOCAL 必须路由至此）。
- CRADLE_CANDIDATE：具备跨项目复用价值的 L1_GLOBAL / L2_STACK 规则，送入 Cradle 候选池。

输出 JSON Schema：
{
  "tier": "L1_GLOBAL | L2_STACK | L3_PROJECT | L4_LOCAL",
  "carrier": "rule | skill",
  "routing": "CODE_FIX_ONLY | HOST_LOCAL | CRADLE_CANDIDATE",
  "canonical_key": {"domain": "kebab-case-domain", "constraint": "kebab-case-constraint"} | null,
  "rule_content": "脱敏后的可执行规则正文（CRADLE_CANDIDATE 时必填，不含私有仓库名与本机路径）",
  "rationale": "简短判定理由"
}
"""


def build_maze_prompts(event: SignalEvent) -> tuple[str, str]:
    """构造发送给 LLM 的系统与用户提示词。"""
    files = ", ".join(event.file_paths) if event.file_paths else "(none)"
    user_prompt = (
        f"source: {event.source.value}\n"
        f"host_repo: {event.host_repo}\n"
        f"session_id: {event.session_id}\n"
        f"file_paths: {files}\n"
        f"summary: {event.summary}\n"
        f"raw_content:\n{event.raw_content}\n"
    )
    return SYSTEM_PROMPT, user_prompt


def _parse_json_response(raw: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    cleaned = CODE_FENCE_RE.sub("", raw.strip()).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMClientError(f"LLM 返回的内容不是合法 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise LLMClientError("LLM 返回的 JSON 顶层必须是对象")
    return parsed


class MazeAnalyzer:
    """对单条 SignalEvent 执行四层归类、载体判定与分流路由。"""

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    def analyze(self, event: SignalEvent) -> MazeDecision:
        system_prompt, user_prompt = build_maze_prompts(event)
        raw_response = self.client.complete_json(system_prompt, user_prompt)
        data = _parse_json_response(raw_response)

        # 硬性架构护栏：L3_PROJECT / L4_LOCAL 不得进入 Cradle，强制降级为 HOST_LOCAL。
        tier_raw = data.get("tier")
        routing_raw = data.get("routing")
        if tier_raw in {t.value for t in LOCAL_ONLY_TIERS} and routing_raw == RoutingDecision.CRADLE_CANDIDATE.value:
            data["routing"] = RoutingDecision.HOST_LOCAL.value
            data["canonical_key"] = None
            note = f"（护栏校正：{RuleTier(tier_raw).value} 仅允许留存本地，已降级为 HOST_LOCAL）"
            data["rationale"] = f"{data.get('rationale', '')}{note}".strip()

        try:
            return MazeDecision.model_validate(data)
        except ValidationError as exc:
            raise LLMClientError(f"MazeDecision 结构化校验失败：{exc}") from exc
