# 架构审计与迁移决策报告

本报告记录 `mesa`（原 `workbench`）重构前对全仓 **115 个受跟踪文件**、完整 Git 历史与 **5 个 GitHub Issues**（附 1 个开放中 PR）的架构审计结论及两项待定设计拍板结果，作为后续分阶段重构编码的直接依据。

## 决策摘要

| 审计与决策项 | 结论 | 核心依据 |
|---|---|---|
| **存量经验与 LFU/阈值代码核查** | **代码层零实现**；仅存在手工版复盘雏形与文档原则 | 全仓及完整 Git 历史中不存在任何 LFU 衰减、分代、指纹归一化或阈值 3 代码；仅有 [`README.md`](../../README.md) 的人工三振原则、[`retro`](../../skills/retro/SKILL.md) 手工复盘技能及 [`evals/records/issues.md`](../../evals/records/issues.md) 静态台账。 |
| **GitHub Issues 与存量清理处置** | **已拍板：`#11`–`#14` 纳入重构；`merge.py`、`#17` 与 PR `#9` 暂时保留，并行探索替代路径** | Issues `#11`–`#14` 直接对应 `Pearl`、`Maze`、`Cradle`、`Forge` 纳入重构；[`scripts/merge.py`](../../scripts/merge.py) 与 Issue `#17` 暂时保留不删，同时并行验证替代路径（如可复用测试保护 CI 检查、分支保护或独立轻量合并链路）；开放中 PR `#9`（`paper` 模板）暂时保留，待 `Sweetwater` 新规范落地后再接入。 |
| **待定设计一：`Sweetwater`** | **已拍板（方案 B）：轻量 Python 同步器 + 受管区块标记 + `.mesa-manifest.json`** | `.github/workflows/` 实测含 **121 处 `${{ }}`**，一旦下发 `Pearl` Actions 或定制 CI，Copier（Jinja2）会产生转义成本与目录改造成本；方案 B 可保持零模板引擎依赖，并精确识别受管区偏离以输出 diff 供 `Maze` 路由。 |
| **待定设计二：`Cradle`** | **已拍板（方案 A）：本机全局 SQLite 状态库（`~/.mesa/cradle.db`）** | `mesa` 为公开仓库，方案 B（远端独立分支）存在私有业务信息泄露风险、高频 Hook 推送延迟与多仓并发 push 冲突；SQLite 由 Python 标准库自带，WAL 模式保障多会话并发安全与 LFU 原地衰减；远端 `Actions` 信号采用本机 `gh api` 增量拉取汇聚。 |

---

## 1.1 存量代码与 GitHub Issues 盘点

### 1. 仓库资产全貌（115 个文件，5,841 行）

| 目录 / 类别 | 文件数 | 现状与架构定位 | 关键缺口（对照新架构） |
|---|---:|---|---|
| `base/` | 2 | `base/AGENTS.md`（54 行）与 `base/CLAUDE.md`（`@AGENTS.md`），当前为“基底层 + 仓库层”两层模型。 | 尚未建立新架构定义的 `AGENTS.md` 四层规则结构（`L1_GLOBAL` / `L2_STACK` / `L3_PROJECT` / `L4_LOCAL`）与受管区块标记。 |
| `scripts/` | 4 | `sync.py`（全局助手同步）、`bootstrap.py`（环境初始化）、`merge.py`（PR 合并护栏）、`check_diagrams.py`（架构图同步检查）。 | `sync.py` 仅分发本机 `~/.claude`/`~/.codex`/`~/.pi`，无 `Host` 仓库级下发、版本清单与本地改动检测能力；无 `Pearl`/`Maze`/`Cradle`/`Forge` 实现。 |
| `templates/` | 34 | `algorithm`（12 文件）与 `fullstack`（22 文件，含 11 个子 agent、1 个 Hook `protect_tests.py`）。 | 仅靠人工“复制一次”，无升级链路；仅存在 `PreToolUse` 测试保护钩子，缺少 `Stop` hook。 |
| `skills/` | 25 | 12 个技能：5 个通用动作、1 个复盘（`retro` v2）、6 个协作角色（`role-*` v1）。 | 经验闭环依赖人工调用 `/retro` 事后汇总，无自动信号采集与阈值过滤。 |
| `.github/workflows/` | 7 | 自检 `ci.yml`、Gemini AI PR 预审（`gemini-{dispatch,invoke,review}.yml`）、3 个可复用业务 CI（`{go,python,web}-ci.yml`）。 | AI 预审雏形已就位（PR `#19`）；但可复用 CI 仅在 `main` 失败时开 issue，未采集 PR CI 失败信号，也缺少独立可复用测试保护检查。 |
| `evals/` | 20 | 七层常见问题清单（14 文件）、算法清单（1 文件）、跨项目记录（3 文件）、评测基线 `baseline.csv`（0 行数据）。 | `issues.md` 仅 1 条记录且直接存于公开库，将未筛候选与正式规则源混放。 |
| `docs/`、`configs/`、`mcp/`、根目录、`tests/` | 23 | 架构与流程文档（4）、同步目标与 MCP 配置（2）、工程配置与文档（10）、7 个 pytest 测试文件。 | `docs/architecture.md` 原将上行闭环四组件标记为 `PLANNED` 虚线节点。 |

### 2. 迁移错位点与 LFU / 阈值逻辑核查

经全仓扫描与完整 Git 历史检索，早期代码中从未实现过任何 LFU 淘汰、分代衰减、指纹归一化或“阈值 3”程序逻辑。相关概念仅存在于三处文档或历史提交中：

1. `README.md` 仅以文字约定“按‘同一个要求说到第三次再沉淀’的原则逐个加”（无代码约束）；
2. 提交 `1809e9f`（PR `#10` 初稿）首次在架构图中将 `Forge` 定义为“引用计数 · 分代 · LFU 衰减 · 阈值 3”，随后在 `386ccfc` 转为规划中组件并登记为 Issue `#14`；
3. `docs/workflow.md` 与 `templates/fullstack/CLAUDE.md` 中的“连续两次失败转人工（阈值 2）”属于单任务 HITL 护栏，并非跨项目规则晋升阈值。

存量手工版经验闭环的错位点及向新架构四组件的拆解迁移映射如下：

| 错位模块 | 精确文件与函数 / 段落定位 | 存量问题 | 拆解迁移目标与动作 |
|---|---|---|---|
| **经验信号采集** | `skills/retro/SKILL.md`（步骤 2 `收集资料`）；`{go,python,web}-ci.yml`（`jobs.alert`）；`templates/fullstack/.claude/hooks/protect_tests.py`（`decide()`） | 采集依赖事后人工 `/retro`；CI `alert` 只管 `main` 失败；`protect_tests.py` 拦截后未留痕。 | **迁入 `Pearl`**：实现统一 `SignalEvent` 与瞬时噪音前置过滤，提供 `Stop` hook、CI/pytest 日志、review 与自检解析入口。 |
| **规则定层与本地改动路由** | `skills/retro/SKILL.md`（步骤 5–6）；`evals/checklists/common-issues/README.md`；`scripts/sync.py`（`Syncer.place()`、`Syncer.backup()`） | 分类与归属判定依赖复盘时人工口头裁决，未映射到 `AGENTS.md` 四层规则；`sync.py` 无法识别本地规则改动去向。 | **迁入 `Maze`**：结构化输出 `MazeDecision`（`L1_GLOBAL`/`L2_STACK`/`L3_PROJECT`/`L4_LOCAL`、`rule`/`skill`、`CODE_FIX_ONLY`/`HOST_LOCAL`/`CRADLE_CANDIDATE` 与 `canonical_key`）。 |
| **候选经验存储** | `evals/records/issues.md`；`evals/records/README.md` | 将单次未验证候选直接写入公开仓库，污染 Git 历史且存在私有上下文泄露风险。 | **迁入 `Cradle`**：剥离至本机 SQLite 状态库 `~/.mesa/cradle.db`，基于确定性指纹去重并按 `host_repo + session_id` 做幂等计数。 |
| **计数 / 衰减 / 阈值与自动提 PR** | `README.md`（文字三振原则）；`skills/retro/SKILL.md`（步骤 7）；`scripts/merge.py`（`run_gh()`、`RestBackend`） | 无自动计数与衰减，单次发现即手工开 PR。 | **留待任务三新建 `Forge`**：本阶段仅在 `Cradle` 预留 `ref_count`、`generation`、`lfu_score` 及达标阈值 3 查询接口。 |

### 3. 历史 GitHub Issues 归类

| 编号 | 标题 | 当前状态 | 分类结论 | 处置说明 |
|---|---|---|---|---|
| **#11** | 规划组件（v1.0 后）：Pearl 多源经验信号采集 | OPEN | **保留纳入重构** | 对应任务二 `pearl/` 实现。 |
| **#12** | 规划组件（v1.0 后）：Maze 信号定层与去向路由 | OPEN | **保留纳入重构** | 对应任务二 `maze/` 实现。 |
| **#13** | 规划组件（v1.0 后）：Cradle 候选经验存储 | OPEN | **保留纳入重构** | 对应任务二 `cradle/`（`~/.mesa/cradle.db` SQLite）实现。 |
| **#14** | 规划组件（v1.0 后）：Forge 候选经验筛选与晋升 | OPEN | **保留纳入重构** | 对应任务三，当前仅在 `Cradle` 预留字段与阈值查询接口。 |
| **#17** | 合并护栏：merge.py 依赖自觉且从未实际使用，评估改为 CI 检查或分支保护 | OPEN | **暂时保留（并行探索替代路径）** | 暂不删除 `scripts/merge.py` 与关闭 `#17`，后续并行探索可复用测试保护 CI 或其他替代准入路径。 |
| *(附)* **PR #9** | 新增 paper 模板（含技能骨架）与 docs-ci.yml | OPEN | **暂时保留（暂缓合入）** | 暂缓合并，待 `Sweetwater` 新下发规范定型后再接入。 |

---

## 1.2 待定设计一：`Sweetwater` 实现方案拍板（方案 B）

### 模板与工作流双大括号语法实测

| 目录 | 文件数 | `${{ }}` | `{{ }}` | `{% %}` / `{# #}` | `<!-- -->` | `$ARGUMENTS` | `${VAR}` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `base/` | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| `skills/` | 25 | 0 | 0 | 0 | 4 | 9 | 0 |
| `templates/` | 34 | 0 | 0 | 0 | 13 | 1 | 0 |
| `.github/workflows/` | 7 | **121** | 0 | 0 | 0 | 0 | 24 |

### 拍板结论：采用方案 B（轻量 Python 同步器 + 受管区块标记 + `.mesa-manifest.json`）

1. **零转义成本**：避免 Copier（Jinja2）与未来下发至 `Host` 的 GitHub Actions `${{ }}` 语法冲突，保持 `Mesa` 源文件原生可 lint 与可测试。
2. **白盒受管边界**：对 `AGENTS.md` 采用 `<!-- MESA:BEGIN/END -->` 受管区块（L1–L3 受管、L4 留给本地）；对整文件受管资产以 `.mesa-manifest.json` 校验 `base_sha256`，偏离时可直接产出 diff 交由 `Maze` 定去向。
3. **统一工具链**：在现有 `scripts/sync.py` 基础上演进，一套工具覆盖全局助手同步与 `Host` 仓库级下发（留待后续任务实施）。

---

## 1.3 待定设计二：`Cradle` 存放位置与存储形态拍板（方案 A）

### 拍板结论：采用方案 A（本机全局 SQLite 状态库 `~/.mesa/cradle.db`）

1. **隐私隔离**：公开仓库 `mesa` 与私有受管子仓库天然隔离，未达标候选规则不推送至公开 Git 分支。
2. **并发与性能**：SQLite 开启 `WAL` 模式与 `busy_timeout`，支持多仓库/多 worktree 会话并发写入及毫秒级非阻塞 Hook 落盘，且由 Python 标准库原生内置。
3. **跨环境与远端衔接**：支持 `MESA_HOME` / `MESA_CRADLE_DB` 环境变量覆写路径；远端 GitHub Actions 信号由本机按需拉取汇聚入库。

---

## 1.4 最小重构迁移原则

1. **现有工程资产**：`scripts/sync.py`、`scripts/bootstrap.py`、`scripts/check_diagrams.py`、`scripts/merge.py` 及全部 7 份既有测试暂保持可用，不破坏已有 `pytest` 与 CI。
2. **任务二最小增量目录**：仅新增实际落地代码的包目录 `pearl/`、`maze/`、`cradle/` 与 `mesa/`（CLI 与下半环流水线入口），不创建空壳目录。
3. **非目标隔离**：本阶段不实现 `Forge` 自动提 PR 与 `Sweetwater` 下发同步，仅在 `cradle/` 预留 `ref_count`、`generation`、`lfu_score` 字段与 `ref_count >= 3` 查询接口。
