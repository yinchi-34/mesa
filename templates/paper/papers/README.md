# 论文总结

每篇论文对应一个文件，命名为 `<年份>-<第一作者姓>-<短标题>.md`，全部小写，以连字符分隔，例如 `2017-vaswani-attention-is-all-you-need.md`。

新建总结时复制 `_template.md`。标题仅写入 front matter 的 `title` 字段，正文不再设一级标题。`status` 取值为 `draft`（未完成）或 `done`（已完成）。`scripts/check_papers.py` 检查文件名、front matter 字段与必备章节，提交前钩子与 CI 均会执行该检查。
