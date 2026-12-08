---
name: architecture-diagram
description: 创建、重绘或更新架构图时使用：按 diagram-design 规范维护自包含 HTML 源文件并导出独立 SVG，执行同步性校验与浏览器渲染目视验收。
argument-hint: "<目标文档或图名>"
---

# 架构图生成与维护（v1）

## 启动参数

调用格式：`/architecture-diagram <目标文档或图名>`。本次参数：$ARGUMENTS

参数为空或显示为未替换的占位符时（例如在 `Codex` 或 `pi` 中调用），以调用方消息中指明的目标文档或图名为准；仍不明确时，先向调用方确认后再开始工作。

## 工具与参考规范

- 架构图的图型选择、版式与视觉图元统一遵循上游 `diagram-design`（`https://github.com/cathrynlavery/diagram-design`）规范。
- 开始前检查当前环境是否已安装 `diagram-design` 技能（例如 `~/.claude/skills/diagram-design` 或 `~/.agents/skills/diagram-design`）：
  - 已安装时，先按任务加载 `diagram-design` 对应的图型参考文件（系统架构图读 `references/type-architecture.md`），绘制后调用其内置脚本执行检查与光栅化导出。
  - 未安装时，按本技能 [references/conventions.md](references/conventions.md) 中的图元、排版与中文可读性约定编写源文件，并在交回内容中注明未运行上游内置检查脚本。

## 步骤

1. **确认架构范围与状态边界**。阅读目标文档与仓库现有实现，明确区分当前版本已实现的组件与远期规划组件。规划中组件及对应链路必须采用虚线弱化样式并标注状态，不得与已实现能力混淆。
2. **编写或更新 `HTML` 源文件**。按 [references/conventions.md](references/conventions.md) 在 `docs/diagrams/<图名>.html` 维护自包含 `HTML + SVG` 源文件：组件、区域与有向关系均使用稳定 `id`，关系显式记录源、目标与方向；严格遵守 `4px` 栅格、正交连线、白底标签遮罩与 `12px` 中文最小字号约束。
3. **导出独立 `SVG` 并执行同步性检查**。从源 `.html` 重新导出 `docs/diagrams/<图名>.svg`（在 `workbench` 中运行 `python scripts/check_diagrams.py --build`，再运行 `python scripts/check_diagrams.py` 验证同步），严禁直接手改生成的 `.svg` 文件。若环境已安装 `diagram-design`，同步对源 `.html` 运行 `self_check.py --offline` 与 `verify_geometry.py`。
4. **执行浏览器渲染与目视验收**。在具备浏览器的环境中打开源 `.html` 预览或导出临时 `PNG`（验收截图放临时目录，不入库），对照 [references/conventions.md](references/conventions.md) 的“浏览器渲染与目视验收清单”逐项核验。若当前运行环境无浏览器，须在交回内容中明确注明“未执行浏览器渲染检查”，留待代码审查环节补齐。
5. **更新文档引用**。在目标 Markdown 文档中通过相对路径引用 `diagrams/<图名>.svg`，移除已被替代的内联 `Mermaid` 代码块。

## 交回内容

首行为“需要确认”或“可以继续”，其后依次列出：

- 源文件（`docs/diagrams/<图名>.html`）、导出产物（`docs/diagrams/<图名>.svg`）与引用文档路径；
- 同步性检查及上游脚本（如已安装 `diagram-design`）的执行结果；
- 浏览器渲染与目视验收逐项结果；未执行时明确写明原因；
- 待确认问题（若无则写“无”）。

## 规则

- 源 `.html` 为唯一编辑事实源，任何图形或文案修改均须先改 `.html` 再重新导出 `.svg`，不得直接编辑 `.svg`。
- 焦点强调色（`accent`）每张图不超过 2 个元素；底部图例必须精确覆盖图中实际使用的全部节点与连线样式，不得遗漏或冗余。
- 涉及中文字符的文本字号不得低于 `12px`，且不得使用等宽字体排印中文。

## 完成标准

- `docs/diagrams/<图名>.html` 与 `docs/diagrams/<图名>.svg` 成对存在且通过同步性检查；
- 已实现组件与规划中组件在视觉样式与图例中清晰区分；
- 已完成浏览器渲染目视验收，或在受限环境中已如实披露未执行项。
