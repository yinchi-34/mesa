# fullstack 模板

> 本文件仅说明模板本身，复制到业务仓库时跳过。

适用于前后端分离、按 [docs/workflow.md](../../docs/workflow.md) 进行多 agent 协作开发的仓库。首个使用场景为划词引用聊天应用（Go + Vue 3）。

spec 模板不在本模板中，由 [requirements-design](../../skills/requirements-design/SKILL.md) 技能提供，经 sync.py 同步至各助手。模板中的角色适用于完整协作档位；轻量档位只使用本领域的 planner、executor、reviewer，见该技能的 references/team-lite.md。

| 文件 | 作用 | 继承方式 |
|------|------|----------|
| AGENTS.md | 仓库层规则：项目框架、规模估算、不做的事，`<!-- -->` 处由项目填写 | 复制一次 |
| CLAUDE.md | `@AGENTS.md` 及 Claude Code 的多 agent 编排规则 | 复制一次 |
| .claude/agents/ | 11 个子 agent 配置：产品经理，前后端规划者、执行者、审查者，4 个后端专项审查者。只含配置，正文引用 role-* 技能 | 复制一次 |
| .claude/settings.json | 禁止助手推送 main、禁止 --no-verify，并配置测试保护钩子 | 复制一次 |
| .claude/hooks/protect_tests.py | PreToolUse 钩子：禁止 agent 修改已有测试文件，允许新建 | 复制一次 |
| docs/api-index.md | 接口影响索引 | 复制一次 |
| docs/notes/ | 问题记录 | 复制一次 |
| lefthook.yml | pre-commit：ruff、eslint、gitleaks；pre-push：pytest、类型检查、前端测试。默认后端 server/、前端 web/ | 复制一次 |
| .github/workflows/ci.yml | 调用 workbench 的 python-ci.yml 与 web-ci.yml，固定版本号 | 引用 |
| .github/dependabot.yml | uv、npm 依赖与 Actions 版本更新 | 复制一次 |

以上三个文件按 Python（uv）+ 前端（pnpm）编写。后端为 Go 时，lefthook 与 CI 改用 algorithm 模板中的对应部分；PR 模板与 algorithm 模板通用。web-ci.yml 要求前端 package.json 提供 lint、typecheck、test 三个脚本。

## 使用方法

1. 将本目录内容复制到业务仓库，同名文件逐一比对后合并。
2. 将 workbench 的 `evals/checklists/common-issues/` 复制为 `docs/checklist/`：通用层次的文件全部复制，语言层与框架层只复制项目使用的技术栈文件（规则见该目录的 README.md）。项目特有的问题追加在对应文件末尾，通用问题回写至 workbench。
3. 填写 AGENTS.md：技术栈、目录结构、规模估算、不做的事。
4. 在 GitHub Projects 中建立看板，设五列：待办、进行中、审查中、待确认、已完成。

## 测试保护

采用两层机制，后一层作为前一层的补充：

1. **钩子**（protect_tests.py）：agent 通过 Edit / Write / MultiEdit 修改已有测试文件时，操作被拒绝；新建测试文件不受限制，以便规划者编写测试。通过 Bash 命令（如 sed -i）进行的修改无法拦截。
2. **合并检查**（workbench 的 merge.py）：PR 修改、删除或重命名已有测试文件时拒绝合并；开发者审阅相关测试后，加 `--allow-test-changes` 参数方可合并。

两层使用同一套测试文件判断规则：除测试文件本身外，conftest.py、测试目录下的 fixtures/、`__fixtures__/`、`__snapshots__/` 与 .snap 快照文件也受保护，因为修改夹具或更新快照同样能让测试通过。

已有测试如需修改，由开发者本人操作。Windows 原生环境若无 `python3` 命令，须将 settings.json 中的 `python3` 改为 `python`。

## 角色正文与子 agent 配置

角色的职责、步骤与规则只在 workbench 的 role-* 技能中维护一份，经 sync.py 同步至 Claude Code 与 Codex。本模板的子 agent 文件只保留工具、模型等配置，并通过 `skills` 字段预加载对应技能；为防止预加载未生效，正文同时要求在缺少技能内容时读取 SKILL.md。

在 Codex 中使用时，直接调用对应的 role-* 技能并在消息中写明参数（领域、功能名或任务编号）即可，无须本模板的子 agent 文件；Codex 不替换 `$ARGUMENTS` 占位符，技能正文已要求此时以消息内容为准。角色技能均设置了 `disable-model-invocation: true`，Claude Code 不会在未指派角色时自动调用；其他工具会忽略该字段。

## 负责人不作为子 agent 的原因

Claude Code 的子 agent 不能调用其他子 agent，运行结束后只能将结果交回主会话。负责人需要调用规划者、执行者和审查者，因此必须作为主会话运行：前后端各开一个会话，各使用一个 git worktree，首条消息以参数形式调用 role-lead 技能，例如 `/role-lead 后端 带引用发送消息`。产品经理会话与两个负责人会话之间仅通过 docs/specs/ 与 docs/api-index.md 沟通。

该分工尚未经过实际项目验证，首次使用时根据实际情况调整，并将改动记录于 workbench 的 CHANGELOG.md。
