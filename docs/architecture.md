# workbench 总架构

本文档定义 `workbench` 的系统定位、核心原则、`v1.0` 已实现架构范围以及远期规划组件的职责边界。

## 定位与核心原则

- **定位**：跨项目 AI 编程规则源与工作流中枢，使 `Claude Code`、`Codex`、`pi` 在不同业务仓库中遵守一致的规则、技能与检查标准。
- **边界**：跨仓库复用的规则、技能、模板与检查沉淀于 `workbench`；仅属于单个项目的上下文留在该项目本地。
- **工具优先**：凡能由格式化工具、linter、本地钩子或 CI 自动检查的约束，优先交由工具执行，不写入提示词。
- **人工把关**：所有进入 `main` 的变更均保留代码审查与人工合并闸门，防止未经检验的改动污染规则源。

## 总架构图

图中实线部分为 `v1.0` 已实现的规则分发与准入链路，虚线部分为 `v1.0` 之后规划的经验上行闭环：

![workbench 总体架构图](diagrams/architecture.svg)

- **规则与配置下行（`Mesa → Sweetwater → Host`，`v1.0`）**：`Mesa` 集中维护基底层规则（`base/AGENTS.md`）、通用技能（`skills/`）、MCP 配置（`mcp/servers.json`）、项目模板（`templates/`）、检查清单（`evals/`）与可复用 CI（`.github/workflows/`）；`Sweetwater` 当前由 `scripts/sync.py` 将基底层、技能与 MCP 分发至各助手全局目录，新业务仓库通过复制 `templates/` 初始化并调用可复用 CI。
- **准入把关与人工复盘（`GitHub PR → Mesa`，`v1.0`）**：所有变更通过功能分支发起 `GitHub PR`，依次通过确定性 CI 检查、代码审查与 `scripts/merge.py` 合并护栏（校验检查结果并拦截未经确认的已有测试文件改动）后压缩合入 `main`；功能收尾时由 `retro` 技能将跨项目进度与问题汇总至 `evals/records/`，通用问题经人工确认后回写 `evals/checklists/`。
- **自动化经验上行闭环（`Host ⇢ Pearl ⇢ Maze ⇢ Cradle ⇄ Forge ⇢ GitHub PR`，规划中）**：`v1.0` 不包含自动化经验学习工作流；图中虚线标识的 `Pearl`、`Maze`、`Cradle`、`Forge` 属于 `v1.0` 之后的远期规划，已在待办任务中独立登记跟踪。

## 组件职责

| 组件 | 所属层级 | 状态 | 职责边界 |
|------|----------|------|----------|
| `Mesa` | 规则源与准入层 | `v1.0` | 规则、技能、MCP 配置、项目模板、检查清单与可复用 CI 的单一事实来源。 |
| `Sweetwater` | 分发与孵化引擎层 | `v1.0` | 规则与配置分发层，当前由 `scripts/sync.py` 同步助手全局目录，配合 `templates/` 初始化业务仓库。 |
| `Host` | 业务仓库运行层 | `v1.0` | 具体业务仓库，承载仓库级 `AGENTS.md`、子 agent 配置、测试保护钩子、可复用 CI 调用及项目代码与测试。 |
| `GitHub PR` | 规则源与准入层 | `v1.0` | 变更准入闸门，执行确定性 CI、代码审查与 `scripts/merge.py` 人工合并护栏。 |
| `Pearl` | 业务仓库运行层 | 规划中（[#11](https://github.com/yinchi-34/workbench/issues/11)） | 多源开发信号非阻塞采集与出仓前脱敏。 |
| `Maze` | 业务仓库运行层 | 规划中（[#12](https://github.com/yinchi-34/workbench/issues/12)） | 信号规则定层、本地改动去向路由与指纹归一化。 |
| `Cradle` | 分发与孵化引擎层 | 规划中（[#13](https://github.com/yinchi-34/workbench/issues/13)） | 跨项目脱敏候选经验存储与隐私隔离。 |
| `Forge` | 分发与孵化引擎层 | 规划中（[#14](https://github.com/yinchi-34/workbench/issues/14)） | 候选经验去重计数、时效衰减筛选与自动发起候选 PR。 |
