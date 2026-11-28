# 问题索引

每个问题一行，只追加不删除。详细过程（AI 的输出、发现方式、修复过程）保留在业务仓库的 docs/notes/，此处以链接指向。

- **层次**：对应常见问题清单的七层：功能、语言、框架与中间件、依赖、资源开销、测试本身、运行环境。
- **范围**：通用（可能在其他项目中重现）或项目特有。
- **清单回写**：通用问题须回写至常见问题清单，此列记录回写的文件，未回写时注明原因。

| 日期 | 仓库 | 功能 / 任务 | 层次 | 范围 | 工具 | 问题概述 | 清单回写 | 详细记录 |
|------|------|-------------|------|------|------|----------|----------|----------|
| 2026-11-28 | workbench | merge.py（合并 PR #5） | 运行环境 | 通用 | Claude Code（云端会话） | merge.py 通过 gh pr view、gh pr checks、gh pr merge 调用 GitHub GraphQL API，而 Claude 云端会话（含项目模式线程）禁止访问该接口，脚本在读取 PR 信息时即终止，合并前的测试文件改动检查与 CI 检查因此失效。现已改为 cli 与 rest 两种后端，云端会话默认使用 rest。retro 技能读取 PR 信息、看板（GitHub Projects）状态更新存在同一问题，尚未处理 | runtime.md 新增“外部接口在目标运行环境中的可用性”一项 | [PR #6](https://github.com/yinchi-34/workbench/pull/6)、[dry-run 记录](https://github.com/yinchi-34/workbench/pull/6#issuecomment-7241800316) |
