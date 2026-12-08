# 更新记录

## 未发布

- 新增 `architecture-diagram` 技能（v1）与 `scripts/check_diagrams.py`：规定架构图基于 `diagram-design` 维护自包含 `HTML` 源文件并导出独立 `SVG`，CI 校验 `SVG` 由源文件生成且未手改；`code-review` 升至 v2，增加涉及架构图时执行浏览器渲染检查项。
- 新增 `docs/architecture.md` 与 `docs/diagrams/architecture.svg`：明确 `workbench` `v1.0` 已实现范围与远期规划组件的职责边界。
- workbench 自身的 Python 环境改由 uv 管理：新增 pyproject.toml（requires-python >=3.11，开发依赖组含 pytest、ruff）、.python-version（3.12）与 uv.lock；测试统一用 pytest 运行；ci.yml 改用 setup-uv，按 3.11 与 3.12 矩阵执行 `uv sync --locked`、ruff 与 `uv run pytest`；README 中的脚本与开发命令改为 `uv run`。“新电脑初始化”更名为“初始化”并统一由 uv 完成：先安装 uv，再由 bootstrap.py 检查工具（新增 uv）并执行 `uv sync --locked` 安装 Python 与开发依赖。
- retro 升至 v2：读取 PR 信息改用 REST 接口（gh api），不再依赖 GraphQL 的 gh pr view / checks，可在 Claude 云端会话中使用。
- algorithm 模板的 CI 改为引用 go-ci.yml@v0.2。v0.1 标签从未创建，且 v0.2 之前的 go-ci.yml 存在 YAML 解析错误，无法使用。
- 基底层新增“文档”规则：spec、计划、README、CHANGELOG、PR 描述、提交信息及审查报告统一采用书面风格，不以第二人称称呼读者，待决事项列为“待确认问题”。
- merge.py 改为策略模式，提供 cli（gh pr 命令，GraphQL）与 rest（仅 gh api）两种后端，`--backend` 默认 auto：Claude 云端会话中选 rest，其他环境选 cli。rest 后端轮询 check run 与 commit status，无任何检查时拒绝，合并时锁定 head sha；PR 参数支持编号与链接。
- 补齐 Python + 前端技术栈的支持：新增可复用 CI python-ci.yml（ruff、pytest，可选 PostgreSQL / Redis 服务容器）与 web-ci.yml（pnpm，lint、类型检查、测试），均保留 main 失败开 issue；fullstack 模板新增 lefthook.yml、CI 调用示例（固定 v0.2，合并后需打标签）与 dependabot.yml；常见问题清单新增 lang-python.md、fw-fastapi.md，并在专项审查对应表中标明。
- write-tests 升至 v2：新增异步与 FastAPI 测试写法（AsyncClient、依赖覆盖、流式与断开）和前端 Vitest + Vue Test Utils 一节。
- 测试保护扩大范围：protect_tests.py 与 merge.py 将 conftest.py、测试目录下的 fixtures/、`__fixtures__/`、`__snapshots__/` 与 .snap 文件视为测试文件，防止通过修改夹具或更新快照让测试通过；testing.md 增加对应检查项。
- 修复 go-ci.yml 中 alert-on-main-failure 的 description 未加引号导致 YAML 解析失败的问题（含 `issues: write` 的冒号），python-ci.yml、web-ci.yml 同样加引号。
- 新增跨项目记录 evals/records/（进度汇总 progress.md、问题索引 issues.md）与 retro 技能（v1）：功能结束后将进度、问题与基线数据汇总到 workbench，通用问题经确认后回写常见问题清单。
- 常见问题清单改为七层（功能、语言、框架与中间件、依赖、资源开销、测试本身、运行环境），移至 evals/checklists/common-issues/，语言层与框架层按技术栈拆分文件（Go、TypeScript、gin、Vue 3、数据库、Redis）。
- spec 模板新增"资源开销估算"表（计算、网络、存储，单列大模型 token）；规模估算增加大模型 token 一项。
- 角色技能与 requirements-design 支持启动参数（argument-hint 与 $ARGUMENTS），参数缺失时先向调用方确认。
- 角色改为技能：新增 role-product-manager、role-lead、role-planner、role-executor、role-reviewer、role-specialist-reviewer（v1，合并原通用版 v2 与 Claude Code 版 v1 的正文），输出示例移入各技能的 references；fullstack 模板的子 agent 文件只保留配置并预加载对应技能；删除 prompts/generic、模板中的 .claude/leads 与 docs/examples。
- 新增 requirements-design 技能（v1）：需求设计拆分为 SKILL.md 与参考文件（spec 模板、规模估算、数据增删改查 / 流式与长连接 / 前端交互三类功能、轻量与完整两档协作方式）；README 改为四步概述，docs/workflow.md 仅保留第二至四步细则；fullstack 模板的 spec 模板移入该技能。
- fullstack 模板新增测试保护钩子 protect_tests.py：禁止 agent 修改已有测试文件，允许新建。
- merge.py：PR 修改、删除或重命名已有测试文件时拒绝合并，指定 --allow-test-changes 方可合并。
- 新增 AI 协作开发工作流：docs/workflow.md、常见问题清单、tech-research 技能（v1）、通用版角色 prompt（v2，流程为后端补充 API 与数据模型、前端反馈、双方交互一轮）、fullstack 模板（Claude Code 子 agent、负责人会话说明、spec 模板、接口影响索引、输出示例）。
- 初始化仓库骨架：基底层、code-review 和 write-tests 技能（v1）、algorithm 模板、可复用 Go CI、MCP 配置（Context7）、Python 同步脚本、评测基线格式。
- 新增 bootstrap.py（检查工具、装 ccusage、配状态栏）和 merge.py（检查全部通过才合并）。
