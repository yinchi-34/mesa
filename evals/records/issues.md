# 问题索引

每个问题一行，只追加不删除。详细过程（AI 的输出、发现方式、修复过程）保留在业务仓库的 docs/notes/，此处以链接指向。

- **层次**：对应常见问题清单的七层：功能、语言、框架与中间件、依赖、资源开销、测试本身、运行环境。
- **范围**：通用（可能在其他项目中重现）或项目特有。
- **清单回写**：通用问题须回写至常见问题清单，此列记录回写的文件，未回写时注明原因。

| 日期 | 仓库 | 功能 / 任务 | 层次 | 范围 | 工具 | 问题概述 | 清单回写 | 详细记录 |
|------|------|-------------|------|------|------|----------|----------|----------|
| 2026-11-28 | workbench | merge.py（合并 PR #5） | 运行环境 | 通用 | Claude Code（云端会话） | merge.py 依赖 gh pr view / checks / merge，底层走 GraphQL；Claude 云端会话（含项目模式线程）禁用 GraphQL，第一步查 PR 即失败，合并前的测试改动检查与 CI 检查全部失效。已改为 cli / rest 双后端，云端自动选 rest。retro 的 gh pr view / checks、看板（GitHub Projects）同样受影响，待处理 | 拟回写 runtime.md：“脚本依赖的接口（如 GraphQL）在目标运行环境中是否可用”，待确认 | [PR #6](https://github.com/yinchi-34/workbench/pull/6)、[dry-run 记录](https://github.com/yinchi-34/workbench/pull/6#issuecomment-7241800316) |
