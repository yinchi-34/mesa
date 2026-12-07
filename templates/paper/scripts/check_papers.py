#!/usr/bin/env python3
"""检查 papers/ 下的论文总结：文件名、front matter 字段与必备章节。

用法（在仓库根目录）：

    python scripts/check_papers.py                 # 检查 papers/ 下全部总结
    python scripts/check_papers.py papers/a.md ... # 只检查指定文件（钩子使用）

papers/ 之外的文件、README.md 以及以 _ 开头的文件（如 _template.md）不检查。
只用标准库，不引入依赖。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PAPERS_DIR = "papers"
NAME_PATTERN = re.compile(r"^(\d{4})-[a-z0-9]+(-[a-z0-9]+)+\.md$")
REQUIRED_FIELDS = ("title", "authors", "year", "url", "status")
STATUSES = ("draft", "done")
# 与 papers/_template.md 保持一致；改章节时两处一起改。
REQUIRED_SECTIONS = ("一句话结论", "研究问题", "方法", "实验与结果", "局限", "个人评价")


def parse_front_matter(text: str) -> dict[str, str] | None:
    """解析开头 --- 之间的 key: value 行；没有 front matter 时返回 None。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t", "#")):
            fields[key.strip()] = value.strip().strip("\"'")
    return None  # 没有结束的 ---


def check_file(path: Path) -> list[str]:
    errors: list[str] = []
    match = NAME_PATTERN.match(path.name)
    if not match:
        errors.append("文件名应为 <年份>-<第一作者姓>-<短标题>.md，全部小写，以连字符分隔")

    fields = parse_front_matter(path.read_text(encoding="utf-8"))
    if fields is None:
        return [*errors, "缺少 front matter（文件开头两行 --- 之间的字段）"]

    for key in REQUIRED_FIELDS:
        if not fields.get(key):
            errors.append(f"front matter 缺少字段或字段为空：{key}")

    year = fields.get("year", "")
    if year and not re.fullmatch(r"\d{4}", year):
        errors.append(f"year 应为四位数字：{year}")
    elif year and match and match.group(1) != year:
        errors.append(f"文件名年份 {match.group(1)} 与 year 字段 {year} 不一致")

    status = fields.get("status", "")
    if status and status not in STATUSES:
        errors.append(f"status 只能是 {' / '.join(STATUSES)}：{status}")

    url = fields.get("url", "")
    if url and not url.startswith(("https://", "http://")):
        errors.append(f"url 应为完整链接：{url}")

    headings = set(re.findall(r"^##\s+(.+?)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE))
    for section in REQUIRED_SECTIONS:
        if section not in headings:
            errors.append(f"缺少章节：## {section}")
    return errors


def should_check(path: Path) -> bool:
    parts = path.as_posix().split("/")
    return (
        PAPERS_DIR in parts[:-1] and path.suffix == ".md" and path.name != "README.md" and not path.name.startswith("_")
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        paths = [Path(a) for a in args]
    else:
        paths = sorted(Path(PAPERS_DIR).rglob("*.md"))
    paths = [p for p in paths if should_check(p) and p.exists()]

    failed = 0
    for path in paths:
        errors = check_file(path)
        if errors:
            failed += 1
            for err in errors:
                print(f"{path.as_posix()}: {err}", file=sys.stderr)

    print(f"检查 {len(paths)} 篇总结，{failed} 篇有问题。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
