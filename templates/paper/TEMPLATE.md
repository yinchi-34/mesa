# paper 模板

> 本文件仅说明模板本身，复制至业务仓库时不包含本文件。

适用于论文总结类仓库：内容以 Markdown 为主，不含业务代码。本模板规定仓库内的格式与检查，并附带 paper-summary 技能骨架。技能骨架仅保留章节结构，总结方法的具体内容在业务仓库中按实际需要补充，不由 workbench 统一维护。

| 文件 | 作用 | 继承方式 |
| --- | --- | --- |
| AGENTS.md | 仓库层规则，`<!-- -->` 处由项目填写 | 复制一次 |
| CLAUDE.md | 一行 `@AGENTS.md` | 复制一次 |
| papers/README.md、papers/_template.md | 命名规则与总结模板 | 复制一次 |
| scripts/check_papers.py | 检查文件名、front matter 字段与必备章节，仅使用标准库 | 复制一次 |
| lefthook.yml | pre-commit：markdownlint、check_papers.py、gitleaks；pre-push：全量 check_papers.py | 复制一次 |
| .markdownlint-cli2.yaml | Markdown 检查规则，关闭行长限制 | 复制一次 |
| .gitignore | 排除 PDF 原文 | 复制一次 |
| .github/workflows/ci.yml | 调用 workbench 的 docs-ci.yml，固定版本号 | 引用 |
| .github/dependabot.yml | Actions 版本更新 | 复制一次 |
| .github/pull_request_template.md | PR 说明模板 | 复制一次 |
| .claude/settings.json | 禁止助手推送 main、禁止使用 --no-verify | 复制一次 |
| .claude/skills/paper-summary/SKILL.md | 论文总结技能骨架，各节以注释说明应填写的内容 | 复制一次 |
| docs/notes/ | 问题记录 | 复制一次 |

check_papers.py 的必备章节与 papers/_template.md 一致，修改章节时须同步修改两处；该脚本的测试位于 workbench 的 tests/test_check_papers.py。

## 使用

1. 新建仓库，将本目录内容（TEMPLATE.md 除外）复制至仓库根目录。
2. 填写 AGENTS.md 中的用途与研究方向，并补充 paper-summary 技能骨架。
3. 克隆后执行一次 `lefthook install`。本地须安装 Node.js（用于运行 markdownlint-cli2）、Python 3 与 gitleaks。

## 待确认问题

- Claude Code 从 `.claude/skills/` 读取仓库级技能，Codex 从 `.agents/skills/` 读取。本模板只在 `.claude/skills/` 保留一份；Codex 与 pi 如需使用，读取方式尚待确定（复制、链接或在 AGENTS.md 中指明路径）。
