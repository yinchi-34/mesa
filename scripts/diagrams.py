#!/usr/bin/env python3
"""基于 diagram-design 规范生成、预览、渲染与检查架构图（Python 3.11+ 标准库）。

用法（在 workbench 根目录）：

    python scripts/diagrams.py build                        # 从源文件生成全部 SVG
    python scripts/diagrams.py preview --out-dir <目录>     # 生成自包含 HTML 预览页
    python scripts/diagrams.py render --out-dir <目录>      # 使用 Playwright 导出验收 PNG
    python scripts/diagrams.py check                        # 依次执行四步检查流程
"""

from __future__ import annotations

import argparse
import hashlib
import html
import math
import os
import re
import sys
import tempfile
import tomllib
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

STABLE_ID_RE = re.compile(r"^[a-z][a-z0-9-]*$")
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")
TABLE_COMP_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|")

SIDES = {"top", "bottom", "left", "right"}
PLACEMENTS = {"above", "below", "left", "right"}
EDGE_STYLES = {"default", "accent", "link", "dashed"}


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    width: float
    height: float
    label: str = ""

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def cx(self) -> float:
        return self.x + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.height / 2.0


@dataclass(frozen=True)
class Segment:
    edge_id: str
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def horizontal(self) -> bool:
        return abs(self.y1 - self.y2) < 1e-6 and abs(self.x2 - self.x1) > 1e-6

    @property
    def vertical(self) -> bool:
        return abs(self.x1 - self.x2) < 1e-6 and abs(self.y2 - self.y1) > 1e-6

    @property
    def min_x(self) -> float:
        return min(self.x1, self.x2)

    @property
    def max_x(self) -> float:
        return max(self.x1, self.x2)

    @property
    def min_y(self) -> float:
        return min(self.y1, self.y2)

    @property
    def max_y(self) -> float:
        return max(self.y1, self.y2)


@dataclass(frozen=True)
class TextSpec:
    text_id: str
    text: str
    x: float
    y: float
    font_size: float
    font_family: str
    anchor: str
    letter_spacing_em: float
    container: Box | None
    kind: str


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def estimate_text_width(text: str, font_size: float, mono: bool, spacing_em: float, typo: dict) -> float:
    """按 diagram-design 逐字符预算估算文本像素宽度。"""
    narrow = float(typo["mono_advance_em"] if mono else typo["sans_advance_em"])
    wide = float(typo["cjk_advance_em"])
    em_total = 0.0
    glyphs = 0
    for ch in text:
        if unicodedata.category(ch) in {"Mn", "Me"}:
            continue
        glyphs += 1
        em_total += wide if unicodedata.east_asian_width(ch) in {"W", "F"} else narrow
    return em_total * font_size + spacing_em * font_size * glyphs


def text_bbox(spec: TextSpec, typo: dict) -> Box:
    mono = "mono" in spec.font_family.casefold()
    width = estimate_text_width(spec.text, spec.font_size, mono, spec.letter_spacing_em, typo)
    height = spec.font_size * 1.15
    if spec.anchor == "middle":
        left = spec.x - width / 2.0
    elif spec.anchor == "end":
        left = spec.x - width
    else:
        left = spec.x
    top = spec.y - spec.font_size * 0.85
    return Box(left, top, width, height, spec.text_id)


def boxes_overlap(a: Box, b: Box, tol: float = 0.0) -> bool:
    return min(a.right, b.right) - max(a.x, b.x) > tol and min(a.bottom, b.bottom) - max(a.y, b.y) > tol


def box_contains(outer: Box, inner: Box, pad_x: float = 0.0, pad_y: float = 0.0, tol: float = 0.5) -> bool:
    return (
        inner.x >= outer.x + pad_x - tol
        and inner.right <= outer.right - pad_x + tol
        and inner.y >= outer.y + pad_y - tol
        and inner.bottom <= outer.bottom - pad_y + tol
    )


def segment_hits_box(seg: Segment, box: Box, margin: float = 0.0) -> bool:
    bx1, by1 = box.x - margin, box.y - margin
    bx2, by2 = box.right + margin, box.bottom + margin
    if seg.horizontal:
        return by1 < seg.y1 < by2 and max(seg.min_x, bx1) < min(seg.max_x, bx2)
    if seg.vertical:
        return bx1 < seg.x1 < bx2 and max(seg.min_y, by1) < min(seg.max_y, by2)
    return True


def fmt_num(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else f"{val:.2f}".rstrip("0").rstrip(".")


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def load_style(repo: Path) -> tuple[dict, str]:
    style_path = repo / "docs" / "diagrams" / "style.toml"
    style = tomllib.loads(style_path.read_text(encoding="utf-8"))
    tpl_path = repo / style["tool"]["template_file"]
    tpl_text = tpl_path.read_text(encoding="utf-8")
    return style, tpl_text


def discover_manifests(repo: Path, explicit: Path | None = None) -> list[Path]:
    if explicit is not None:
        return [explicit.resolve()]
    diag_dir = repo / "docs" / "diagrams"
    if not diag_dir.is_dir():
        return []
    return sorted(p for p in diag_dir.glob("*.toml") if p.name != "style.toml")


def port_point(node: dict, side: str, offset: float = 0.0) -> tuple[float, float]:
    x, y, w, h = float(node["x"]), float(node["y"]), float(node["width"]), float(node["height"])
    if side == "top":
        return x + w / 2.0 + offset, y
    if side == "bottom":
        return x + w / 2.0 + offset, y + h
    if side == "left":
        return x, y + h / 2.0 + offset
    if side == "right":
        return x + w, y + h / 2.0 + offset
    raise ValueError(f"未知连接边 {side!r}")


def edge_points(edge: dict, nodes_by_id: dict[str, dict]) -> list[tuple[float, float]]:
    src = nodes_by_id[edge["source"]]
    dst = nodes_by_id[edge["target"]]
    p0 = port_point(src, edge["source_side"], float(edge.get("source_offset", 0.0)))
    p1 = port_point(dst, edge["target_side"], float(edge.get("target_offset", 0.0)))
    waypoints = [(float(pt[0]), float(pt[1])) for pt in edge.get("waypoints", [])]
    return [p0, *waypoints, p1]


def points_to_segments(edge_id: str, pts: list[tuple[float, float]]) -> list[Segment]:
    return [Segment(edge_id, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1)]


def build_rounded_path(pts: list[tuple[float, float]], radius: float) -> str:
    """将正交折线点列转换为 r=radius 的圆角 SVG path。"""
    if len(pts) == 2:
        return f"M {fmt_num(pts[0][0])},{fmt_num(pts[0][1])} L {fmt_num(pts[1][0])},{fmt_num(pts[1][1])}"
    parts = [f"M {fmt_num(pts[0][0])},{fmt_num(pts[0][1])}"]
    for i in range(1, len(pts) - 1):
        prev_pt, cur_pt, next_pt = pts[i - 1], pts[i], pts[i + 1]
        dx1, dy1 = cur_pt[0] - prev_pt[0], cur_pt[1] - prev_pt[1]
        dx2, dy2 = next_pt[0] - cur_pt[0], next_pt[1] - cur_pt[1]
        len1, len2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
        r = min(radius, len1 / 2.0, len2 / 2.0)
        ux1, uy1 = dx1 / len1, dy1 / len1
        ux2, uy2 = dx2 / len2, dy2 / len2
        in_x, in_y = cur_pt[0] - ux1 * r, cur_pt[1] - uy1 * r
        out_x, out_y = cur_pt[0] + ux2 * r, cur_pt[1] + uy2 * r
        parts.append(f"L {fmt_num(in_x)},{fmt_num(in_y)}")
        parts.append(f"Q {fmt_num(cur_pt[0])},{fmt_num(cur_pt[1])} {fmt_num(out_x)},{fmt_num(out_y)}")
    parts.append(f"L {fmt_num(pts[-1][0])},{fmt_num(pts[-1][1])}")
    return " ".join(parts)


def compute_edge_label_geometry(
    edge: dict,
    segs: list[Segment],
    style: dict,
) -> tuple[Box, TextSpec] | None:
    label = edge.get("label", "").strip()
    if not label:
        return None
    typo = style["typography"]
    seg_idx = int(edge.get("label_segment", len(segs) // 2))
    seg = segs[seg_idx]
    placement = edge.get("label_placement", "above" if seg.horizontal else "right")
    gap = float(edge.get("label_gap", 8.0))
    font_px = float(typo["edge_label_px"])
    cjk = has_cjk(label)
    family = typo["sans"] if cjk else typo["mono"]
    spacing = 0.0 if cjk else 0.06
    est_w = estimate_text_width(label, font_px, not cjk, spacing, typo)
    mask_w = float(math.ceil((est_w + 14.0) / 4.0) * 4)
    mask_h = 20.0 if cjk else 16.0
    mx, my = (seg.x1 + seg.x2) / 2.0, (seg.y1 + seg.y2) / 2.0
    shift = float(edge.get("label_shift", 0.0))

    if placement == "above":
        box = Box(mx + shift - mask_w / 2.0, seg.min_y - gap - mask_h, mask_w, mask_h, f"mask:{edge['id']}")
    elif placement == "below":
        box = Box(mx + shift - mask_w / 2.0, seg.max_y + gap, mask_w, mask_h, f"mask:{edge['id']}")
    elif placement == "left":
        box = Box(seg.min_x - gap - mask_w, my + shift - mask_h / 2.0, mask_w, mask_h, f"mask:{edge['id']}")
    elif placement == "right":
        box = Box(seg.max_x + gap, my + shift - mask_h / 2.0, mask_w, mask_h, f"mask:{edge['id']}")
    else:
        raise ValueError(f"边 {edge['id']} 使用了未知标签位置 {placement!r}")

    text_y = box.y + mask_h - 5.0
    spec = TextSpec(
        text_id=f"edge-label:{edge['id']}",
        text=label,
        x=box.cx,
        y=text_y,
        font_size=font_px,
        font_family=family,
        anchor="middle",
        letter_spacing_em=spacing,
        container=box,
        kind="edge_label",
    )
    return box, spec


@dataclass
class RenderedDiagram:
    svg_element: str
    standalone_svg: str
    preview_html: str
    zones: list[Box]
    zone_rails: dict[str, Box]
    nodes: dict[str, Box]
    segments: list[Segment]
    masks: dict[str, Box]
    texts: list[TextSpec]


def compile_diagram(manifest: dict, style: dict, tpl_text: str) -> RenderedDiagram:
    diag = manifest["diagram"]
    slug = diag["id"]
    vb = [int(v) for v in diag["viewbox"]]
    pal = style["palette"]
    typo = style["typography"]
    lay = style["layout"]
    treatments = style["treatments"]

    lines: list[str] = []
    zone_boxes: list[Box] = []
    zone_rails: dict[str, Box] = {}
    node_boxes: dict[str, Box] = {}
    all_segments: list[Segment] = []
    masks: dict[str, Box] = {}
    texts: list[TextSpec] = []

    vb_str = f"{vb[0]} {vb[1]} {vb[2]} {vb[3]}"
    lines.append(
        f'      <svg id="{esc(slug)}-root" viewBox="{vb_str}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="{esc(slug)}-title {esc(slug)}-desc">'
    )
    lines.append(f'        <title id="{esc(slug)}-title">{esc(diag["title"])}</title>')
    lines.append(f'        <desc id="{esc(slug)}-desc">{esc(diag["desc"])}</desc>')
    lines.append("        <defs>")
    for suffix, color in (
        ("arrow", pal["muted"]),
        ("arrow-accent", pal["accent"]),
        ("arrow-link", pal["link"]),
    ):
        lines.append(
            f'          <marker id="{esc(slug)}-{suffix}" markerWidth="8" markerHeight="6" '
            f'refX="7" refY="3" orient="auto">'
            f'<polygon points="0 0, 8 3, 0 6" fill="{color}"/></marker>'
        )
    lines.append("        </defs>")
    lines.append(f'        <rect x="{vb[0]}" y="{vb[1]}" width="{vb[2]}" height="{vb[3]}" fill="{pal["paper"]}"/>')

    # 1. 区域层（zones）：先绘制容器与左侧标题栏，避免与中间及右侧垂直连线相交。
    for z in manifest.get("zones", []):
        zx, zy, zw, zh = float(z["x"]), float(z["y"]), float(z["width"]), float(z["height"])
        zbox = Box(zx, zy, zw, zh, f"zone:{z['id']}")
        zone_boxes.append(zbox)
        lines.append(
            f'        <rect id="zone-{esc(z["id"])}" x="{fmt_num(zx)}" y="{fmt_num(zy)}" '
            f'width="{fmt_num(zw)}" height="{fmt_num(zh)}" rx="{lay["zone_radius"]}" '
            f'fill="{pal["ink"]}" fill-opacity="{pal["zone_fill_opacity"]}" '
            f'stroke="{pal["ink"]}" stroke-opacity="{pal["zone_stroke_opacity"]}" stroke-width="1"/>'
        )
        rail_x = zx + 20.0
        rail_w = float(z.get("header_width", 160.0))
        rail_box = Box(rail_x, zy + 16.0, rail_w, zh - 32.0, f"zone-rail:{z['id']}")
        zone_rails[z["id"]] = rail_box

        code_y = zy + 36.0
        title_y = zy + 62.0
        summary_y = zy + 86.0
        code_spec = TextSpec(
            text_id=f"zone-code:{z['id']}",
            text=z["code"],
            x=rail_x,
            y=code_y,
            font_size=float(typo["zone_code_px"]),
            font_family=typo["mono"],
            anchor="start",
            letter_spacing_em=0.14,
            container=rail_box,
            kind="zone_code",
        )
        title_spec = TextSpec(
            text_id=f"zone-title:{z['id']}",
            text=z["name"],
            x=rail_x,
            y=title_y,
            font_size=float(typo["zone_title_px"]),
            font_family=typo["sans"],
            anchor="start",
            letter_spacing_em=0.0,
            container=rail_box,
            kind="zone_title",
        )
        texts.extend([code_spec, title_spec])
        lines.append(
            f'        <text data-text-id="{esc(code_spec.text_id)}" x="{fmt_num(code_spec.x)}" '
            f'y="{fmt_num(code_spec.y)}" fill="{pal["soft"]}" font-size="{fmt_num(code_spec.font_size)}" '
            f'font-weight="500" font-family="{esc(code_spec.font_family)}" '
            f'text-anchor="start" letter-spacing="0.14em">{esc(code_spec.text)}</text>'
        )
        lines.append(
            f'        <text data-text-id="{esc(title_spec.text_id)}" x="{fmt_num(title_spec.x)}" '
            f'y="{fmt_num(title_spec.y)}" fill="{pal["ink"]}" font-size="{fmt_num(title_spec.font_size)}" '
            f'font-weight="600" font-family="{esc(title_spec.font_family)}" '
            f'text-anchor="start">{esc(title_spec.text)}</text>'
        )
        if z.get("summary"):
            sum_spec = TextSpec(
                text_id=f"zone-summary:{z['id']}",
                text=z["summary"],
                x=rail_x,
                y=summary_y,
                font_size=float(typo["zone_summary_px"]),
                font_family=typo["sans"],
                anchor="start",
                letter_spacing_em=0.0,
                container=rail_box,
                kind="zone_summary",
            )
            texts.append(sum_spec)
            lines.append(
                f'        <text data-text-id="{esc(sum_spec.text_id)}" x="{fmt_num(sum_spec.x)}" '
                f'y="{fmt_num(sum_spec.y)}" fill="{pal["muted"]}" font-size="{fmt_num(sum_spec.font_size)}" '
                f'font-family="{esc(sum_spec.font_family)}" text-anchor="start">{esc(sum_spec.text)}</text>'
            )

    nodes_by_id = {n["id"]: n for n in manifest.get("nodes", [])}

    # 2. 连线层（edges）：在节点框之前绘制，保证线段置于节点底层。
    pending_labels: list[tuple[str, Box, TextSpec, str]] = []
    for e in manifest.get("edges", []):
        pts = edge_points(e, nodes_by_id)
        segs = points_to_segments(e["id"], pts)
        all_segments.extend(segs)
        estyle = e.get("style", "default")
        if estyle == "accent":
            stroke, width, marker, dash = pal["accent"], "1.4", f"{slug}-arrow-accent", ""
        elif estyle == "link":
            stroke, width, marker, dash = pal["link"], "1.2", f"{slug}-arrow-link", ""
        elif estyle == "dashed":
            stroke, width, marker, dash = pal["muted"], "1.1", f"{slug}-arrow", "4,3"
        else:
            stroke, width, marker, dash = pal["muted"], "1.2", f"{slug}-arrow", ""

        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        if len(pts) == 2 and (abs(pts[0][0] - pts[1][0]) < 1e-6 or abs(pts[0][1] - pts[1][1]) < 1e-6):
            lines.append(
                f'        <line id="edge-{esc(e["id"])}" '
                f'x1="{fmt_num(pts[0][0])}" y1="{fmt_num(pts[0][1])}" '
                f'x2="{fmt_num(pts[1][0])}" y2="{fmt_num(pts[1][1])}" '
                f'stroke="{stroke}" stroke-width="{width}"{dash_attr} '
                f'marker-end="url(#{esc(marker)})"/>'
            )
        else:
            d_str = build_rounded_path(pts, float(lay["corner_radius"]))
            lines.append(
                f'        <path id="edge-{esc(e["id"])}" d="{d_str}" fill="none" '
                f'stroke="{stroke}" stroke-width="{width}"{dash_attr} '
                f'marker-end="url(#{esc(marker)})"/>'
            )

        label_info = compute_edge_label_geometry(e, segs, style)
        if label_info is not None:
            m_box, t_spec = label_info
            masks[e["id"]] = m_box
            texts.append(t_spec)
            label_color = pal["accent"] if estyle == "accent" else pal["soft"]
            pending_labels.append((e["id"], m_box, t_spec, label_color))

    # 3. 连线标签层（edge label masks + text）：白底遮罩保证清晰可读，且留出 6-12px 间距不压线。
    for edge_id, m_box, t_spec, label_color in pending_labels:
        lines.append(
            f'        <rect id="mask-{esc(edge_id)}" x="{fmt_num(m_box.x)}" y="{fmt_num(m_box.y)}" '
            f'width="{fmt_num(m_box.width)}" height="{fmt_num(m_box.height)}" rx="2" fill="{pal["paper"]}"/>'
        )
        ls_attr = f' letter-spacing="{t_spec.letter_spacing_em:g}em"' if t_spec.letter_spacing_em else ""
        lines.append(
            f'        <text data-text-id="{esc(t_spec.text_id)}" x="{fmt_num(t_spec.x)}" '
            f'y="{fmt_num(t_spec.y)}" fill="{label_color}" font-size="{fmt_num(t_spec.font_size)}" '
            f'font-weight="500" font-family="{esc(t_spec.font_family)}" '
            f'text-anchor="middle"{ls_attr}>{esc(t_spec.text)}</text>'
        )

    # 4. 节点层（nodes）：先铺不透明 paper 底色遮罩，再绘样式框、类型角标、名称与说明。
    pad_x = float(lay["node_inner_padding_x"])
    for n in manifest.get("nodes", []):
        nx, ny, nw, nh = float(n["x"]), float(n["y"]), float(n["width"]), float(n["height"])
        nbox = Box(nx, ny, nw, nh, f"node:{n['id']}")
        node_boxes[n["id"]] = nbox
        tr = treatments[n["treatment"]]
        lines.append(
            f'        <rect x="{fmt_num(nx)}" y="{fmt_num(ny)}" width="{fmt_num(nw)}" '
            f'height="{fmt_num(nh)}" rx="{lay["node_radius"]}" fill="{pal["paper"]}"/>'
        )
        fill_op = f' fill-opacity="{tr["fill_opacity"]}"' if float(tr["fill_opacity"]) < 1.0 else ""
        stroke_op = f' stroke-opacity="{tr["stroke_opacity"]}"' if float(tr["stroke_opacity"]) < 1.0 else ""
        dash_attr = f' stroke-dasharray="{tr["stroke_dasharray"]}"' if tr["stroke_dasharray"] else ""
        lines.append(
            f'        <rect id="node-{esc(n["id"])}" x="{fmt_num(nx)}" y="{fmt_num(ny)}" '
            f'width="{fmt_num(nw)}" height="{fmt_num(nh)}" rx="{lay["node_radius"]}" '
            f'fill="{tr["fill"]}"{fill_op} stroke="{tr["stroke"]}"{stroke_op} '
            f'stroke-width="1"{dash_attr}/>'
        )

        tag_text = n["tag"]
        tag_font = float(typo["node_tag_px"])
        tag_est = estimate_text_width(tag_text, tag_font, True, 0.08, typo)
        tag_w = float(math.ceil((tag_est + 10.0) / 4.0) * 4)
        tag_x, tag_y, tag_h = nx + 10.0, ny + 8.0, 14.0
        tag_box = Box(tag_x, tag_y, tag_w, tag_h, f"tag:{n['id']}")
        lines.append(
            f'        <rect x="{fmt_num(tag_x)}" y="{fmt_num(tag_y)}" width="{fmt_num(tag_w)}" '
            f'height="{fmt_num(tag_h)}" rx="{lay["tag_radius"]}" fill="none" '
            f'stroke="{tr["tag_stroke"]}" stroke-opacity="{tr["tag_stroke_opacity"]}" stroke-width="0.8"/>'
        )
        tag_spec = TextSpec(
            text_id=f"node-tag:{n['id']}",
            text=tag_text,
            x=tag_box.cx,
            y=tag_y + 10.0,
            font_size=tag_font,
            font_family=typo["mono"],
            anchor="middle",
            letter_spacing_em=0.08,
            container=tag_box,
            kind="node_tag",
        )
        inner_box = Box(nx + pad_x, ny + 26.0, nw - 2.0 * pad_x, nh - 32.0, f"node-inner:{n['id']}")
        name_spec = TextSpec(
            text_id=f"node-name:{n['id']}",
            text=n["name"],
            x=nbox.cx,
            y=ny + 48.0,
            font_size=float(typo["node_name_px"]),
            font_family=typo["sans"],
            anchor="middle",
            letter_spacing_em=0.0,
            container=inner_box,
            kind="node_name",
        )
        sub_cjk = has_cjk(n["sublabel"])
        sub_spec = TextSpec(
            text_id=f"node-sublabel:{n['id']}",
            text=n["sublabel"],
            x=nbox.cx,
            y=ny + 70.0,
            font_size=float(typo["node_sublabel_px"]),
            font_family=typo["sans"] if sub_cjk else typo["mono"],
            anchor="middle",
            letter_spacing_em=0.0,
            container=inner_box,
            kind="node_sublabel",
        )
        texts.extend([tag_spec, name_spec, sub_spec])
        lines.append(
            f'        <text data-text-id="{esc(tag_spec.text_id)}" x="{fmt_num(tag_spec.x)}" '
            f'y="{fmt_num(tag_spec.y)}" fill="{tr["tag_text"]}" font-size="{fmt_num(tag_spec.font_size)}" '
            f'font-family="{esc(tag_spec.font_family)}" text-anchor="middle" '
            f'letter-spacing="0.08em">{esc(tag_spec.text)}</text>'
        )
        lines.append(
            f'        <text data-text-id="{esc(name_spec.text_id)}" x="{fmt_num(name_spec.x)}" '
            f'y="{fmt_num(name_spec.y)}" fill="{pal["ink"]}" font-size="{fmt_num(name_spec.font_size)}" '
            f'font-weight="600" font-family="{esc(name_spec.font_family)}" '
            f'text-anchor="middle">{esc(name_spec.text)}</text>'
        )
        lines.append(
            f'        <text data-text-id="{esc(sub_spec.text_id)}" x="{fmt_num(sub_spec.x)}" '
            f'y="{fmt_num(sub_spec.y)}" fill="{pal["muted"]}" font-size="{fmt_num(sub_spec.font_size)}" '
            f'font-family="{esc(sub_spec.font_family)}" text-anchor="middle">{esc(sub_spec.text)}</text>'
        )

    # 5. 编辑批注（callouts，最多 2 处）
    for c in manifest.get("callouts", []):
        cx, cy, cw, ch = float(c["x"]), float(c["y"]), float(c["width"]), float(c["height"])
        lines.append(
            f'        <line x1="{fmt_num(cx)}" y1="{fmt_num(cy + 4)}" x2="{fmt_num(cx)}" '
            f'y2="{fmt_num(cy + ch - 4)}" stroke="{pal["accent"]}" stroke-opacity="0.55" stroke-width="2"/>'
        )
        tx = cx + 14.0
        inner_cbox = Box(tx, cy, cw - 16.0, ch, f"callout-inner:{c['id']}")
        eye_spec = TextSpec(
            text_id=f"callout-eyebrow:{c['id']}",
            text=c["eyebrow"],
            x=tx,
            y=cy + 18.0,
            font_size=float(typo["callout_eyebrow_px"]),
            font_family=typo["mono"],
            anchor="start",
            letter_spacing_em=0.14,
            container=inner_cbox,
            kind="callout_eyebrow",
        )
        texts.append(eye_spec)
        lines.append(
            f'        <text data-text-id="{esc(eye_spec.text_id)}" x="{fmt_num(eye_spec.x)}" '
            f'y="{fmt_num(eye_spec.y)}" fill="{pal["accent"]}" font-size="{fmt_num(eye_spec.font_size)}" '
            f'font-weight="500" font-family="{esc(eye_spec.font_family)}" '
            f'text-anchor="start" letter-spacing="0.14em">{esc(eye_spec.text)}</text>'
        )
        for idx, body_line in enumerate(c.get("lines", [])):
            ly = cy + 42.0 + idx * 22.0
            b_spec = TextSpec(
                text_id=f"callout-line:{c['id']}:{idx}",
                text=body_line,
                x=tx,
                y=ly,
                font_size=float(typo["callout_body_px"]),
                font_family=typo["serif"],
                anchor="start",
                letter_spacing_em=0.0,
                container=inner_cbox,
                kind="callout_body",
            )
            texts.append(b_spec)
            lines.append(
                f'        <text data-text-id="{esc(b_spec.text_id)}" x="{fmt_num(b_spec.x)}" '
                f'y="{fmt_num(b_spec.y)}" fill="{pal["muted"]}" font-size="{fmt_num(b_spec.font_size)}" '
                f'font-style="italic" font-family="{esc(b_spec.font_family)}" '
                f'text-anchor="start">{esc(b_spec.text)}</text>'
            )

    # 6. 底部水平图例条（legend）
    legend = manifest.get("legend")
    if legend:
        ly = float(legend["y"])
        lx1, lx2 = float(vb[0] + 40), float(vb[0] + vb[2] - 40)
        lines.append(
            f'        <line x1="{fmt_num(lx1)}" y1="{fmt_num(ly)}" x2="{fmt_num(lx2)}" '
            f'y2="{fmt_num(ly)}" stroke="{pal["ink"]}" stroke-opacity="0.12" stroke-width="1"/>'
        )
        hdr_spec = TextSpec(
            text_id="legend-header",
            text="LEGEND",
            x=lx1,
            y=ly + 18.0,
            font_size=float(typo["legend_header_px"]),
            font_family=typo["mono"],
            anchor="start",
            letter_spacing_em=0.16,
            container=None,
            kind="legend_header",
        )
        texts.append(hdr_spec)
        lines.append(
            f'        <text data-text-id="legend-header" x="{fmt_num(hdr_spec.x)}" '
            f'y="{fmt_num(hdr_spec.y)}" fill="{pal["soft"]}" font-size="{fmt_num(hdr_spec.font_size)}" '
            f'font-weight="500" font-family="{esc(hdr_spec.font_family)}" '
            f'text-anchor="start" letter-spacing="0.16em">LEGEND</text>'
        )
        for idx, item in enumerate(legend.get("items", [])):
            row_y = ly + 36.0 + int(item.get("row", 0)) * 24.0
            ix = float(item["x"])
            kind = item["kind"]
            if kind.startswith("node:"):
                tr = treatments[kind.split(":", 1)[1]]
                f_op = f' fill-opacity="{tr["fill_opacity"]}"' if float(tr["fill_opacity"]) < 1.0 else ""
                s_op = f' stroke-opacity="{tr["stroke_opacity"]}"' if float(tr["stroke_opacity"]) < 1.0 else ""
                d_at = f' stroke-dasharray="{tr["stroke_dasharray"]}"' if tr["stroke_dasharray"] else ""
                lines.append(
                    f'        <rect x="{fmt_num(ix)}" y="{fmt_num(row_y - 10)}" width="16" height="12" rx="2" '
                    f'fill="{tr["fill"]}"{f_op} stroke="{tr["stroke"]}"{s_op} stroke-width="1"{d_at}/>'
                )
                tx = ix + 24.0
            else:
                edge_kind = kind.split(":", 1)[1]
                if edge_kind == "accent":
                    sc, sw, mk, da = pal["accent"], "1.4", f"{slug}-arrow-accent", ""
                elif edge_kind == "dashed":
                    sc, sw, mk, da = pal["muted"], "1.1", f"{slug}-arrow", ' stroke-dasharray="4,3"'
                else:
                    sc, sw, mk, da = pal["muted"], "1.2", f"{slug}-arrow", ""
                lines.append(
                    f'        <line x1="{fmt_num(ix)}" y1="{fmt_num(row_y - 4)}" x2="{fmt_num(ix + 28)}" '
                    f'y2="{fmt_num(row_y - 4)}" stroke="{sc}" stroke-width="{sw}"{da} '
                    f'marker-end="url(#{esc(mk)})"/>'
                )
                tx = ix + 36.0

            item_spec = TextSpec(
                text_id=f"legend-item:{idx}",
                text=item["label"],
                x=tx,
                y=row_y,
                font_size=float(typo["legend_item_px"]),
                font_family=typo["sans"],
                anchor="start",
                letter_spacing_em=0.0,
                container=None,
                kind="legend_item",
            )
            texts.append(item_spec)
            lines.append(
                f'        <text data-text-id="{esc(item_spec.text_id)}" x="{fmt_num(item_spec.x)}" '
                f'y="{fmt_num(item_spec.y)}" fill="{pal["muted"]}" font-size="{fmt_num(item_spec.font_size)}" '
                f'font-family="{esc(item_spec.font_family)}" text-anchor="start">{esc(item_spec.text)}</text>'
            )

    lines.append("      </svg>")
    svg_element = "\n".join(lines)
    unindented_svg = "\n".join(line[6:] if line.startswith("      ") else line for line in lines)
    header_comment = (
        f"<!-- Generated by scripts/diagrams.py from docs/diagrams/ "
        f"(diagram-design {style['tool']['version']} @ {style['tool']['commit'][:7]}). DO NOT EDIT. -->"
    )
    standalone_svg = f'<?xml version="1.0" encoding="UTF-8"?>\n{header_comment}\n{unindented_svg}\n'

    preview_html = (
        tpl_text.replace("{{PAGE_TITLE}}", esc(diag["title"]))
        .replace("{{EYEBROW}}", esc(diag["eyebrow"]))
        .replace("{{TITLE}}", esc(diag["title"]))
        .replace("{{VIEWBOX_WIDTH}}", str(vb[2]))
        .replace("{{SVG_BLOCK}}", svg_element)
    )
    return RenderedDiagram(
        svg_element=svg_element,
        standalone_svg=standalone_svg,
        preview_html=preview_html,
        zones=zone_boxes,
        zone_rails=zone_rails,
        nodes=node_boxes,
        segments=all_segments,
        masks=masks,
        texts=texts,
    )


# ---- 四步检查流程 ----


def check_manifest(repo: Path, manifest: dict, style: dict, tpl_text: str) -> list[str]:
    """第 1 步：清单与工具模板版本完整性检查。"""
    errors: list[str] = []
    tool = style.get("tool", {})
    if tool.get("name") != "diagram-design":
        errors.append("style.toml 中 tool.name 必须固定为 'diagram-design'")
    if tool.get("repository") != "https://github.com/cathrynlavery/diagram-design":
        errors.append("style.toml 中 tool.repository 必须指向 cathrynlavery/diagram-design")
    if not tool.get("version"):
        errors.append("style.toml 缺少锁定的 tool.version")
    if not COMMIT_SHA_RE.match(str(tool.get("commit", ""))):
        errors.append("style.toml 中 tool.commit 必须为完整 40 位提交哈希")
    actual_sha = hashlib.sha256(tpl_text.encode("utf-8")).hexdigest()
    if actual_sha != tool.get("template_sha256"):
        errors.append(f"template.html 哈希不匹配：期望 {tool.get('template_sha256')}，实际 {actual_sha}")

    diag = manifest.get("diagram", {})
    for req in ("id", "type", "eyebrow", "title", "desc", "viewbox", "svg_output"):
        if not diag.get(req):
            errors.append(f"[diagram] 缺少必填字段 {req!r}")
    if diag.get("id") and not STABLE_ID_RE.match(diag["id"]):
        errors.append(f"diagram.id {diag['id']!r} 不符合稳定 ID 规范")
    vb = diag.get("viewbox", [])
    if len(vb) != 4 or vb[2] <= 0 or vb[3] <= 0:
        errors.append("diagram.viewbox 必须为 [0, 0, 正宽, 正高]")

    lay = style["layout"]
    treatments = style["treatments"]
    zones = manifest.get("zones", [])
    nodes = manifest.get("nodes", [])
    edges = manifest.get("edges", [])

    if len(nodes) > int(lay["max_nodes"]):
        errors.append(f"节点数量 {len(nodes)} 超出预算上限 {lay['max_nodes']}")
    if len(edges) > int(lay["max_edges"]):
        errors.append(f"关系数量 {len(edges)} 超出预算上限 {lay['max_edges']}")
    if len(manifest.get("callouts", [])) > 2:
        errors.append("批注（callouts）数量不得超过 2 处")

    zone_ids: set[str] = set()
    for z in zones:
        zid = z.get("id", "")
        if not STABLE_ID_RE.match(zid):
            errors.append(f"区域 ID {zid!r} 不符合稳定 ID 规范")
        if zid in zone_ids:
            errors.append(f"重复的区域 ID {zid!r}")
        zone_ids.add(zid)

    node_ids: set[str] = set()
    focal_count = 0
    for n in nodes:
        nid = n.get("id", "")
        if not STABLE_ID_RE.match(nid):
            errors.append(f"组件 ID {nid!r} 不符合稳定 ID 规范")
        if nid in node_ids:
            errors.append(f"重复的组件 ID {nid!r}")
        node_ids.add(nid)
        if n.get("zone") not in zone_ids:
            errors.append(f"组件 {nid!r} 引用了不存在的区域 {n.get('zone')!r}")
        tr = n.get("treatment", "")
        if tr not in treatments:
            errors.append(f"组件 {nid!r} 使用了未定义的样式角色 {tr!r}")
        if tr == "focal":
            focal_count += 1
    if focal_count > int(lay["max_focal_nodes"]):
        errors.append(f"焦点组件（focal）数量 {focal_count} 超出上限 {lay['max_focal_nodes']}")

    edge_ids: set[str] = set()
    connected_nodes: set[str] = set()
    directed_pairs: set[tuple[str, str]] = set()
    for e in edges:
        eid = e.get("id", "")
        if not STABLE_ID_RE.match(eid):
            errors.append(f"关系 ID {eid!r} 不符合稳定 ID 规范")
        if eid in edge_ids:
            errors.append(f"重复的关系 ID {eid!r}")
        edge_ids.add(eid)
        src, dst = e.get("source", ""), e.get("target", "")
        direction = e.get("direction", "")
        if direction != "forward":
            errors.append(f"关系 {eid!r} 必须显式记录 direction = 'forward'（当前为 {direction!r}）")
        if src not in node_ids:
            errors.append(f"关系 {eid!r} 的源组件 {src!r} 不存在")
        if dst not in node_ids:
            errors.append(f"关系 {eid!r} 的目标组件 {dst!r} 不存在")
        if src and src == dst:
            errors.append(f"关系 {eid!r} 不允许自环（{src!r} -> {dst!r}）")
        if e.get("source_side") not in SIDES:
            errors.append(f"关系 {eid!r} 的 source_side {e.get('source_side')!r} 非法")
        if e.get("target_side") not in SIDES:
            errors.append(f"关系 {eid!r} 的 target_side {e.get('target_side')!r} 非法")
        if e.get("style", "default") not in EDGE_STYLES:
            errors.append(f"关系 {eid!r} 的 style {e.get('style')!r} 非法")
        if e.get("label_placement") and e["label_placement"] not in PLACEMENTS:
            errors.append(f"关系 {eid!r} 的 label_placement {e['label_placement']!r} 非法")
        connected_nodes.update((src, dst))
        directed_pairs.add((src, dst))

    isolated = sorted(node_ids - connected_nodes)
    if isolated:
        errors.append(f"存在未接入任何关系的孤立组件：{', '.join(isolated)}")

    semantics = manifest.get("semantics", {})
    for chain in semantics.get("required_paths", []):
        for a, b in zip(chain, chain[1:], strict=False):
            if (a, b) not in directed_pairs:
                errors.append(f"缺失架构必经有向链路：{a} -> {b}")

    legend_items = manifest.get("legend", {}).get("items", [])
    if legend_items:
        used_kinds = {f"node:{n['treatment']}" for n in nodes} | {f"edge:{e.get('style', 'default')}" for e in edges}
        declared_kinds = {item.get("kind", "") for item in legend_items}
        if used_kinds != declared_kinds:
            missing_k = sorted(used_kinds - declared_kinds)
            extra_k = sorted(declared_kinds - used_kinds)
            errors.append(f"图例未精确覆盖已使用样式：缺失 {missing_k}，冗余 {extra_k}")

    doc_ref = diag.get("doc_ref")
    if doc_ref:
        doc_path = repo / doc_ref
        if not doc_path.is_file():
            errors.append(f"diagram.doc_ref 指向的文档不存在：{doc_ref}")
        else:
            doc_text = doc_path.read_text(encoding="utf-8")
            doc_comps = set(TABLE_COMP_RE.findall(doc_text))
            manifest_comps = {n["name"] for n in nodes}
            if doc_comps and doc_comps != manifest_comps:
                missing_in_diag = sorted(doc_comps - manifest_comps)
                extra_in_diag = sorted(manifest_comps - doc_comps)
                errors.append(f"{doc_ref} 组件表与架构图清单不一致：图缺失 {missing_in_diag}，图多出 {extra_in_diag}")
    return errors


def check_sync(repo: Path, manifest: dict, rendered: RenderedDiagram) -> list[str]:
    """第 2 步：生成产物同步性与文档引用一致性检查。"""
    errors: list[str] = []
    diag = manifest["diagram"]
    svg_path = repo / diag["svg_output"]
    if not svg_path.is_file():
        errors.append(f"缺少生成的 SVG 文件 {diag['svg_output']}，请运行 python scripts/diagrams.py build")
    else:
        on_disk = svg_path.read_text(encoding="utf-8")
        if on_disk != rendered.standalone_svg:
            errors.append(f"{diag['svg_output']} 与源文件重新生成结果不一致，请运行 python scripts/diagrams.py build")

    doc_ref = diag.get("doc_ref")
    if doc_ref and (repo / doc_ref).is_file():
        doc_path = repo / doc_ref
        doc_text = doc_path.read_text(encoding="utf-8")
        if "```mermaid" in doc_text:
            errors.append(f"{doc_ref} 仍包含内联 mermaid 代码块，应统一引用生成的 SVG")
        rel_svg = Path(os.path.relpath(svg_path, doc_path.parent)).as_posix()
        if rel_svg not in doc_text:
            errors.append(f"{doc_ref} 未引用架构图产物 {rel_svg}")
    return errors


def check_geometry(manifest: dict, style: dict, rendered: RenderedDiagram) -> list[str]:
    """第 3 步：几何布局、文字裁切、标题穿线、连线交叉、箭头方向与中文可读性检查。"""
    errors: list[str] = []
    diag = manifest["diagram"]
    slug = diag["id"]
    vb = [float(v) for v in diag["viewbox"]]
    typo = style["typography"]
    lay = style["layout"]
    grid = int(lay["grid"])
    margin = float(lay["outer_margin"])

    # 3.1 XML 合法性与无障碍契约
    try:
        root = ET.fromstring(rendered.standalone_svg)
    except ET.ParseError as exc:
        return [f"生成的 SVG 不是合法 XML：{exc}"]

    if root.get("role") != "img":
        errors.append("SVG 根元素缺少 role='img'")
    expected_labels = f"{slug}-title {slug}-desc"
    if root.get("aria-labelledby") != expected_labels:
        errors.append(f"SVG aria-labelledby 应为 {expected_labels!r}")
    children = list(root)
    if len(children) < 2 or not children[0].tag.endswith("title") or not children[1].tag.endswith("desc"):
        errors.append("SVG 前两个子元素必须依次为 <title> 与 <desc>")

    # 3.2 4px 栅格与区域/节点包含及互斥
    for val in vb:
        if int(val) % grid != 0:
            errors.append(f"viewBox 数值 {val:g} 未对齐 {grid}px 栅格")
    canvas_safe = Box(vb[0] + margin, vb[1] + margin, vb[2] - 2 * margin, vb[3] - 2 * margin, "canvas")

    for z in manifest.get("zones", []):
        for key in ("x", "y", "width", "height"):
            if int(z[key]) % grid != 0:
                errors.append(f"区域 {z['id']} 的 {key}={z[key]} 未对齐 {grid}px 栅格")
    for i, za in enumerate(rendered.zones):
        if not box_contains(canvas_safe, za):
            errors.append(f"{za.label} 超出 viewBox 安全边距")
        for zb in rendered.zones[i + 1 :]:
            if boxes_overlap(za, zb, tol=0.5):
                errors.append(f"{za.label} 与 {zb.label} 发生重叠")

    zones_by_id = {z["id"]: Box(z["x"], z["y"], z["width"], z["height"], z["id"]) for z in manifest.get("zones", [])}
    node_list = list(rendered.nodes.items())
    for n in manifest.get("nodes", []):
        for key in ("x", "y", "width", "height"):
            if int(n[key]) % grid != 0:
                errors.append(f"组件 {n['id']} 的 {key}={n[key]} 未对齐 {grid}px 栅格")
        nbox = rendered.nodes[n["id"]]
        zbox = zones_by_id[n["zone"]]
        if not box_contains(zbox, nbox, pad_x=16.0, pad_y=16.0):
            errors.append(f"组件 {n['id']} 超出所属区域 {n['zone']} 的内边距边界")
        rail = rendered.zone_rails.get(n["zone"])
        if rail and boxes_overlap(rail, nbox, tol=0.5):
            errors.append(f"组件 {n['id']} 与所属区域左侧标题栏重叠")

    for i, (id_a, box_a) in enumerate(node_list):
        for id_b, box_b in node_list[i + 1 :]:
            if boxes_overlap(box_a, box_b, tol=0.5):
                errors.append(f"组件 {id_a} 与组件 {id_b} 发生几何重叠")

    # 3.3 中文可读性与文字裁切检查
    min_cjk = float(typo["cjk_min_px"])
    est_boxes: list[tuple[TextSpec, Box]] = []
    for spec in rendered.texts:
        tb = text_bbox(spec, typo)
        est_boxes.append((spec, tb))
        if not box_contains(canvas_safe, tb):
            errors.append(f"文本 {spec.text_id} ({spec.text!r}) 超出画布安全边界")
        if has_cjk(spec.text):
            if spec.font_size < min_cjk:
                errors.append(
                    f"中文文本 {spec.text_id} ({spec.text!r}) 字号 {spec.font_size:g}px 低于下限 {min_cjk:g}px"
                )
            if "mono" in spec.font_family.casefold():
                errors.append(f"中文文本 {spec.text_id} 不得使用等宽字体族")
            if spec.letter_spacing_em > 0.04:
                errors.append(f"中文文本 {spec.text_id} 字距 {spec.letter_spacing_em:g}em 过宽")
        req_pad_x = 0.0 if spec.anchor == "start" else 2.0
        if spec.container is not None and not box_contains(spec.container, tb, pad_x=req_pad_x, pad_y=0.0):
            errors.append(f"文本裁切风险：{spec.text_id} ({spec.text!r}) 估算包围盒超出容器 {spec.container.label}")

    for i, (sa, ba) in enumerate(est_boxes):
        for sb, bb in est_boxes[i + 1 :]:
            if boxes_overlap(ba, bb, tol=0.5):
                errors.append(f"文本重叠：{sa.text_id} ({sa.text!r}) 与 {sb.text_id} ({sb.text!r}) 重叠")

    # 3.4 标题穿线检查（任何文本或标签遮罩不得跨越区域边框、节点边框或连线）
    zone_borders: list[Segment] = []
    for z in rendered.zones:
        zone_borders.extend(
            [
                Segment(z.label, z.x, z.y, z.right, z.y),
                Segment(z.label, z.x, z.bottom, z.right, z.bottom),
                Segment(z.label, z.x, z.y, z.x, z.bottom),
                Segment(z.label, z.right, z.y, z.right, z.bottom),
            ]
        )

    for spec, tb in est_boxes:
        for zb_seg in zone_borders:
            if segment_hits_box(zb_seg, tb, margin=1.0):
                errors.append(f"标题穿线：{spec.text_id} ({spec.text!r}) 与区域边框 {zb_seg.edge_id} 相交")
        for seg in rendered.segments:
            if segment_hits_box(seg, tb, margin=2.0):
                errors.append(f"标题穿线：{spec.text_id} ({spec.text!r}) 与连线 {seg.edge_id} 相交或过近")

    min_gap = float(lay["label_stroke_min_gap"])
    max_gap = float(lay["label_stroke_max_gap"])
    segs_by_edge: dict[str, list[Segment]] = {}
    for seg in rendered.segments:
        segs_by_edge.setdefault(seg.edge_id, []).append(seg)

    for edge in manifest.get("edges", []):
        eid = edge["id"]
        if eid not in rendered.masks:
            continue
        mbox = rendered.masks[eid]
        for zb_seg in zone_borders:
            if segment_hits_box(zb_seg, mbox, margin=1.0):
                errors.append(f"标签压框：连线标签遮罩 {eid} 与区域边框 {zb_seg.edge_id} 相交")
        for nid, nbox in rendered.nodes.items():
            if boxes_overlap(mbox, nbox, tol=-2.0):
                errors.append(f"标签遮挡：连线标签遮罩 {eid} 与组件框 {nid} 重叠或间距不足")
        for seg in rendered.segments:
            if segment_hits_box(seg, mbox, margin=0.5):
                errors.append(f"标签压线：连线标签遮罩 {eid} 压住连线 {seg.edge_id}")

        seg_idx = int(edge.get("label_segment", len(segs_by_edge[eid]) // 2))
        own_seg = segs_by_edge[eid][seg_idx]
        if own_seg.horizontal:
            dist = min(abs(own_seg.y1 - mbox.bottom), abs(mbox.y - own_seg.y1))
        else:
            dist = min(abs(own_seg.x1 - mbox.right), abs(mbox.x - own_seg.x1))
        if not (min_gap - 0.5 <= dist <= max_gap + 0.5):
            errors.append(f"连线标签间距不合规：{eid} 遮罩距连线 {dist:g}px，应在 [{min_gap:g}, {max_gap:g}]px 范围内")

    # 3.5 箭头方向、端口间距、正交性、穿越节点与连线交叉检查
    nodes_by_id = {n["id"]: n for n in manifest.get("nodes", [])}
    corner_clear = float(lay["port_corner_clearance"])
    port_gap = float(lay["shared_port_min_gap"])
    par_gap = float(lay["parallel_connector_min_gap"])
    ports_per_edge: dict[tuple[str, str], list[tuple[float, str]]] = {}

    for edge in manifest.get("edges", []):
        eid = edge["id"]
        pts = edge_points(edge, nodes_by_id)
        segs = segs_by_edge[eid]
        for seg in segs:
            if not (seg.horizontal or seg.vertical):
                errors.append(f"非正交连线：{eid} 存在斜线段 ({seg.x1:g},{seg.y1:g})->({seg.x2:g},{seg.y2:g})")

        # 校验起点正交向外离开源节点指定边
        src_box = rendered.nodes[edge["source"]]
        first = segs[0]
        s_side = edge["source_side"]
        if s_side == "top" and not (
            abs(first.y1 - src_box.y) < 1e-6
            and first.y2 < first.y1
            and src_box.x + corner_clear <= first.x1 <= src_box.right - corner_clear
        ):
            errors.append(f"箭头方向/起点错误：{eid} 未从 {edge['source']} 顶边正交向上离开")
        elif s_side == "bottom" and not (
            abs(first.y1 - src_box.bottom) < 1e-6
            and first.y2 > first.y1
            and src_box.x + corner_clear <= first.x1 <= src_box.right - corner_clear
        ):
            errors.append(f"箭头方向/起点错误：{eid} 未从 {edge['source']} 底边正交向下离开")
        elif s_side == "left" and not (
            abs(first.x1 - src_box.x) < 1e-6
            and first.x2 < first.x1
            and src_box.y + corner_clear <= first.y1 <= src_box.bottom - corner_clear
        ):
            errors.append(f"箭头方向/起点错误：{eid} 未从 {edge['source']} 左边正交向左离开")
        elif s_side == "right" and not (
            abs(first.x1 - src_box.right) < 1e-6
            and first.x2 > first.x1
            and src_box.y + corner_clear <= first.y1 <= src_box.bottom - corner_clear
        ):
            errors.append(f"箭头方向/起点错误：{eid} 未从 {edge['source']} 右边正交向右离开")

        # 校验终点箭头正交向内指向目标节点指定边
        dst_box = rendered.nodes[edge["target"]]
        last = segs[-1]
        t_side = edge["target_side"]
        if t_side == "top" and not (
            abs(last.y2 - dst_box.y) < 1e-6
            and last.y2 > last.y1
            and dst_box.x + corner_clear <= last.x2 <= dst_box.right - corner_clear
        ):
            errors.append(f"箭头方向错误：{eid} 终点箭头未正交向下指向 {edge['target']} 顶边")
        elif t_side == "bottom" and not (
            abs(last.y2 - dst_box.bottom) < 1e-6
            and last.y2 < last.y1
            and dst_box.x + corner_clear <= last.x2 <= dst_box.right - corner_clear
        ):
            errors.append(f"箭头方向错误：{eid} 终点箭头未正交向上指向 {edge['target']} 底边")
        elif t_side == "left" and not (
            abs(last.x2 - dst_box.x) < 1e-6
            and last.x2 > last.x1
            and dst_box.y + corner_clear <= last.y2 <= dst_box.bottom - corner_clear
        ):
            errors.append(f"箭头方向错误：{eid} 终点箭头未正交向右指向 {edge['target']} 左边")
        elif t_side == "right" and not (
            abs(last.x2 - dst_box.right) < 1e-6
            and last.x2 < last.x1
            and dst_box.y + corner_clear <= last.y2 <= dst_box.bottom - corner_clear
        ):
            errors.append(f"箭头方向错误：{eid} 终点箭头未正交向左指向 {edge['target']} 右边")

        s_coord = pts[0][0] if s_side in {"top", "bottom"} else pts[0][1]
        t_coord = pts[-1][0] if t_side in {"top", "bottom"} else pts[-1][1]
        ports_per_edge.setdefault((edge["source"], s_side), []).append((s_coord, eid))
        ports_per_edge.setdefault((edge["target"], t_side), []).append((t_coord, eid))

        for nid, nbox in rendered.nodes.items():
            if nid in {edge["source"], edge["target"]}:
                continue
            for seg in segs:
                if segment_hits_box(seg, nbox, margin=-0.5):
                    errors.append(f"连线穿越非端点组件：{eid} 穿过组件 {nid}")

    for (nid, side), entries in ports_per_edge.items():
        ordered = sorted(entries)
        for (c1, e1), (c2, e2) in zip(ordered, ordered[1:], strict=False):
            if abs(c2 - c1) < port_gap - 1e-6:
                errors.append(
                    f"同边连接点过近：组件 {nid} 的 {side} 边上 {e1} 与 {e2} 间距 {abs(c2 - c1):g}px < {port_gap:g}px"
                )

    for i, sa in enumerate(rendered.segments):
        for sb in rendered.segments[i + 1 :]:
            if sa.edge_id == sb.edge_id:
                continue
            if sa.horizontal and sb.horizontal:
                overlap_x = min(sa.max_x, sb.max_x) - max(sa.min_x, sb.min_x)
                dist_y = abs(sa.y1 - sb.y1)
                if overlap_x > 0.5 and dist_y < par_gap - 1e-6:
                    errors.append(
                        f"平行连线过近或重叠：{sa.edge_id} 与 {sb.edge_id} 垂直间距 {dist_y:g}px < {par_gap:g}px"
                    )
            elif sa.vertical and sb.vertical:
                overlap_y = min(sa.max_y, sb.max_y) - max(sa.min_y, sb.min_y)
                dist_x = abs(sa.x1 - sb.x1)
                if overlap_y > 0.5 and dist_x < par_gap - 1e-6:
                    errors.append(
                        f"平行连线过近或重叠：{sa.edge_id} 与 {sb.edge_id} 水平间距 {dist_x:g}px < {par_gap:g}px"
                    )
            elif sa.horizontal and sb.vertical:
                if sa.min_x < sb.x1 < sa.max_x and sb.min_y < sa.y1 < sb.max_y:
                    errors.append(f"连线交叉：{sa.edge_id} 与 {sb.edge_id} 在 ({sb.x1:g},{sa.y1:g}) 相交")
            elif sa.vertical and sb.horizontal:
                if sb.min_x < sa.x1 < sb.max_x and sa.min_y < sb.y1 < sa.max_y:
                    errors.append(f"连线交叉：{sa.edge_id} 与 {sb.edge_id} 在 ({sa.x1:g},{sb.y1:g}) 相交")

    return errors


def check_rendered_browser(
    manifest: dict,
    rendered: RenderedDiagram,
    mode: str,
    png_dir: Path | None = None,
    scale: int = 2,
) -> tuple[str, list[str]]:
    """第 4 步：使用无头 Chromium 实测 DOM 渲染包围盒并导出 PNG。返回 (状态, 错误列表)。"""
    if mode == "never":
        return "SKIP", ["已通过 --render never 显式跳过浏览器实际渲染检查"]
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        msg = "当前 Python 环境未安装 playwright，跳过浏览器实际渲染检查"
        return ("FAIL", [msg]) if mode == "always" else ("SKIP", [msg])

    diag = manifest["diagram"]
    vb = [int(v) for v in diag["viewbox"]]
    errors: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        html_path = Path(tmp) / f"{diag['id']}.html"
        html_path.write_text(rendered.preview_html, encoding="utf-8")
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(
                        viewport={"width": vb[2] + 160, "height": vb[3] + 240},
                        device_scale_factor=scale,
                    )
                    page.goto(html_path.resolve().as_uri(), wait_until="load", timeout=10_000)
                    page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
                    measured: dict[str, dict[str, float]] = page.evaluate(
                        """() => {
                            const out = {};
                            for (const el of document.querySelectorAll('svg text[data-text-id]')) {
                                const b = el.getBBox();
                                out[el.getAttribute('data-text-id')] = {
                                    x: b.x, y: b.y, width: b.width, height: b.height
                                };
                            }
                            return out;
                        }"""
                    )
                    if png_dir is not None:
                        png_dir.mkdir(parents=True, exist_ok=True)
                        out_png = png_dir / f"{diag['id']}.png"
                        page.locator("svg").first.screenshot(path=str(out_png), omit_background=True)
                finally:
                    browser.close()
        except Exception as exc:  # noqa: BLE001
            msg = f"无法启动 Chromium 执行实际渲染检查：{exc}"
            return ("FAIL", [msg]) if mode == "always" else ("SKIP", [msg])

    real_boxes: list[tuple[TextSpec, Box]] = []
    for spec in rendered.texts:
        m = measured.get(spec.text_id)
        if not m or m["width"] <= 0 or m["height"] <= 0:
            errors.append(f"渲染缺失：浏览器中未测得文本 {spec.text_id} 的有效像素尺寸")
            continue
        rb = Box(m["x"], m["y"], m["width"], m["height"], spec.text_id)
        real_boxes.append((spec, rb))
        if spec.container is not None and not box_contains(spec.container, rb, pad_x=0.0, pad_y=0.0, tol=2.0):
            errors.append(
                f"实际渲染裁切：{spec.text_id} ({spec.text!r}) 实测框 "
                f"({rb.x:.1f},{rb.y:.1f},{rb.width:.1f}x{rb.height:.1f}) 超出容器 {spec.container.label}"
            )

    for i, (sa, ba) in enumerate(real_boxes):
        for sb, bb in real_boxes[i + 1 :]:
            if boxes_overlap(ba, bb, tol=1.0):
                errors.append(f"实际渲染重叠：{sa.text_id} 与 {sb.text_id} 在浏览器渲染后重叠")

    return ("FAIL" if errors else "PASS"), errors


# ---- CLI 子命令 ----


def cmd_build(repo: Path, manifest_arg: Path | None) -> int:
    style, tpl_text = load_style(repo)
    manifests = discover_manifests(repo, manifest_arg)
    for mpath in manifests:
        manifest = tomllib.loads(mpath.read_text(encoding="utf-8"))
        m_errors = check_manifest(repo, manifest, style, tpl_text)
        if m_errors:
            for err in m_errors:
                print(f"[FAIL] {mpath.name}: {err}", file=sys.stderr)
            return 1
        rendered = compile_diagram(manifest, style, tpl_text)
        out_svg = repo / manifest["diagram"]["svg_output"]
        out_svg.parent.mkdir(parents=True, exist_ok=True)
        out_svg.write_text(rendered.standalone_svg, encoding="utf-8", newline="\n")
        print(f"已生成 {out_svg.relative_to(repo)}")
    return 0


def cmd_preview(repo: Path, out_dir: Path, manifest_arg: Path | None) -> int:
    style, tpl_text = load_style(repo)
    out_dir.mkdir(parents=True, exist_ok=True)
    for mpath in discover_manifests(repo, manifest_arg):
        manifest = tomllib.loads(mpath.read_text(encoding="utf-8"))
        rendered = compile_diagram(manifest, style, tpl_text)
        html_path = out_dir / f"{mpath.stem}.html"
        html_path.write_text(rendered.preview_html, encoding="utf-8", newline="\n")
        print(f"已生成预览 HTML：{html_path}")
    return 0


def cmd_render(repo: Path, out_dir: Path, scale: int, manifest_arg: Path | None) -> int:
    style, tpl_text = load_style(repo)
    out_dir.mkdir(parents=True, exist_ok=True)
    for mpath in discover_manifests(repo, manifest_arg):
        manifest = tomllib.loads(mpath.read_text(encoding="utf-8"))
        rendered = compile_diagram(manifest, style, tpl_text)
        html_path = out_dir / f"{mpath.stem}.html"
        html_path.write_text(rendered.preview_html, encoding="utf-8", newline="\n")
        status, errs = check_rendered_browser(manifest, rendered, "always", png_dir=out_dir, scale=scale)
        if status != "PASS":
            for err in errs:
                print(f"[FAIL] {mpath.name}: {err}", file=sys.stderr)
            return 1
        print(f"已生成预览 HTML 与验收 PNG：{out_dir / (manifest['diagram']['id'] + '.png')}")
    return 0


def cmd_check(repo: Path, render_mode: str, png_dir: Path | None, manifest_arg: Path | None) -> int:
    style, tpl_text = load_style(repo)
    manifests = discover_manifests(repo, manifest_arg)
    if not manifests:
        print("[PASS] 当前无架构图清单文件需要检查。")
        return 0

    failed = False
    for mpath in manifests:
        manifest = tomllib.loads(mpath.read_text(encoding="utf-8"))
        name = mpath.name
        m_errs = check_manifest(repo, manifest, style, tpl_text)
        if m_errs:
            print(f"[FAIL] {name} · 1/4 清单完整性检查未通过：")
            for err in m_errs:
                print(f"  - {err}")
            failed = True
            continue
        print(f"[PASS] {name} · 1/4 清单与版本完整性检查通过")

        rendered = compile_diagram(manifest, style, tpl_text)
        s_errs = check_sync(repo, manifest, rendered)
        if s_errs:
            print(f"[FAIL] {name} · 2/4 生成产物同步性检查未通过：")
            for err in s_errs:
                print(f"  - {err}")
            failed = True
        else:
            print(f"[PASS] {name} · 2/4 生成产物同步性检查通过")

        g_errs = check_geometry(manifest, style, rendered)
        if g_errs:
            print(f"[FAIL] {name} · 3/4 几何布局与可读性检查未通过：")
            for err in g_errs:
                print(f"  - {err}")
            failed = True
        else:
            print(f"[PASS] {name} · 3/4 几何布局、防穿线、箭头方向与中文可读性检查通过")

        r_status, r_msgs = check_rendered_browser(manifest, rendered, render_mode, png_dir=png_dir, scale=1)
        if r_status == "PASS":
            print(f"[PASS] {name} · 4/4 浏览器实际渲染效果检查通过")
        elif r_status == "SKIP":
            print(f"[SKIP] {name} · 4/4 实际渲染效果检查未执行：{'; '.join(r_msgs)}")
        else:
            print(f"[FAIL] {name} · 4/4 浏览器实际渲染效果检查未通过：")
            for err in r_msgs:
                print(f"  - {err}")
            failed = True

    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="workbench 架构图生成与检查工具")
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="仓库根目录",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="从源文件重新生成全部 SVG")
    p_build.add_argument("--manifest", type=Path, help="仅构建单个清单文件")

    p_prev = sub.add_parser("preview", help="生成自包含 HTML 预览文件")
    p_prev.add_argument("--out-dir", type=Path, required=True, help="预览文件输出目录")
    p_prev.add_argument("--manifest", type=Path, help="仅预览单个清单文件")

    p_rend = sub.add_parser("render", help="生成 HTML 并导出 PNG 验收图")
    p_rend.add_argument("--out-dir", type=Path, required=True, help="PNG 与 HTML 输出目录")
    p_rend.add_argument("--scale", type=int, default=2, choices=[1, 2, 3], help="导出像素缩放倍率")
    p_rend.add_argument("--manifest", type=Path, help="仅渲染单个清单文件")

    p_chk = sub.add_parser("check", help="执行四步架构图检查流程")
    p_chk.add_argument(
        "--render",
        choices=["auto", "always", "never"],
        default="auto",
        help="浏览器实际渲染检查策略（默认 auto）",
    )
    p_chk.add_argument("--png-dir", type=Path, help="检查时顺带导出 1x 验收 PNG 的目录")
    p_chk.add_argument("--manifest", type=Path, help="仅检查单个清单文件")

    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    if args.command == "build":
        return cmd_build(repo, args.manifest)
    if args.command == "preview":
        return cmd_preview(repo, args.out_dir.resolve(), args.manifest)
    if args.command == "render":
        return cmd_render(repo, args.out_dir.resolve(), args.scale, args.manifest)
    return cmd_check(repo, args.render, args.png_dir.resolve() if args.png_dir else None, args.manifest)


if __name__ == "__main__":
    sys.exit(main())
