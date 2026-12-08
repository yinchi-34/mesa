#!/usr/bin/env python3
"""从 docs/diagrams/*.html 源文件生成独立 SVG，或校验 SVG 由源文件生成且未手改。

用法（在 workbench 根目录，Python 3.11+ 标准库）：

    python scripts/check_diagrams.py          # 校验所有 .html 与 .svg 成对同步
    python scripts/check_diagrams.py --build  # 从 .html 重新导出同名 .svg
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path

STRIP_BLOCKS_RE = re.compile(r"<!--[\s\S]*?-->|<(?:style|script)\b[^>]*>[\s\S]*?</(?:style|script)\s*>", re.I)
SVG_TAG_RE = re.compile(r"<(?P<close>/?)svg\b(?:\s+(?:\"[^\"]*\"|'[^']*'|[^'\">])*)?(?P<self>/?)>", re.I)


def extract_top_svg(html_text: str, src_name: str) -> str:
    """提取源 HTML 中首个顶层 <svg>...</svg> 片段并校验 XML 合法性。"""
    masked = STRIP_BLOCKS_RE.sub(lambda m: " " * len(m.group(0)), html_text)
    depth = 0
    start = -1
    for match in SVG_TAG_RE.finditer(masked):
        if match.group("close"):
            if depth > 0:
                depth -= 1
                if depth == 0:
                    # 仅当 <svg> 前同行只有缩进时才带上缩进（供 dedent 对齐）；否则从 <svg> 本身开始
                    line_start = html_text.rfind("\n", 0, start) + 1
                    if html_text[line_start:start].strip():
                        line_start = start
                    raw = textwrap.dedent(html_text[line_start : match.end()]).strip()
                    try:
                        root = ET.fromstring(raw)
                    except ET.ParseError as exc:
                        raise ValueError(f"{src_name} 中的 <svg> 不是合法 XML：{exc}") from exc
                    if not root.tag.endswith("svg"):
                        raise ValueError(f"{src_name} 顶层元素不是 <svg>")
                    return raw
        elif not match.group("self"):
            if depth == 0:
                start = match.start()
            depth += 1
    raise ValueError(f"{src_name} 中未找到完整的顶层 <svg>...</svg>")


def render_expected_svg(html_path: Path, rel_label: str) -> str:
    normalized_html = html_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    digest = hashlib.sha256(normalized_html.encode("utf-8")).hexdigest()[:16]
    svg_body = extract_top_svg(normalized_html, rel_label)
    header = f"<!-- Generated from {rel_label} (sha256:{digest}). DO NOT EDIT. -->"
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{header}\n{svg_body}\n'


def sync_diagrams(diagrams_dir: Path, repo_root: Path, build: bool) -> list[str]:
    if not diagrams_dir.is_dir():
        return []
    html_files = {p.stem: p for p in sorted(diagrams_dir.glob("*.html"))}
    svg_files = {p.stem: p for p in sorted(diagrams_dir.glob("*.svg"))}
    errors: list[str] = []

    for orphan in sorted(svg_files.keys() - html_files.keys()):
        errors.append(f"{svg_files[orphan].relative_to(repo_root)} 缺少对应的同名 .html 源文件")

    for stem, html_path in sorted(html_files.items()):
        rel_html = html_path.relative_to(repo_root).as_posix()
        svg_path = diagrams_dir / f"{stem}.svg"
        rel_svg = svg_path.relative_to(repo_root).as_posix()
        try:
            expected = render_expected_svg(html_path, rel_html)
        except ValueError as exc:
            errors.append(str(exc))
            continue

        if build:
            svg_path.write_text(expected, encoding="utf-8", newline="\n")
            print(f"已导出 {rel_svg}")
            continue

        if not svg_path.is_file():
            errors.append(f"缺少导出产物 {rel_svg}，请运行 python scripts/check_diagrams.py --build")
        elif svg_path.read_text(encoding="utf-8").replace("\r\n", "\n") != expected:
            errors.append(f"{rel_svg} 与源文件 {rel_html} 不同步（或被直接手改），请重新运行 --build")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="架构图 HTML 源文件与导出 SVG 同步检查")
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="仓库根目录",
    )
    parser.add_argument("--dir", type=Path, help="指定图目录（默认 <repo>/docs/diagrams）")
    parser.add_argument("--build", action="store_true", help="从 .html 重新生成同名 .svg")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    target_dir = args.dir.resolve() if args.dir else repo / "docs" / "diagrams"
    errors = sync_diagrams(target_dir, repo, args.build)
    if errors:
        for err in errors:
            print(f"错误：{err}", file=sys.stderr)
        return 1
    if not args.build:
        print("架构图同步检查通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
