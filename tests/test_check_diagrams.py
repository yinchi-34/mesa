import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_diagrams  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
NS = 'xmlns="http://www.w3.org/2000/svg"'

SAMPLE_HTML = f"""<!DOCTYPE html>
<html lang="zh-CN">
<body>
  <!-- <svg><text>commented</text></svg> -->
  <div>
    <svg id="demo-root" viewBox="0 0 120 80" {NS}
         role="img" aria-labelledby="demo-title">
      <title id="demo-title">示例架构图</title>
      <rect x="0" y="0" width="120" height="80" fill="#f5f5f5"/>
    </svg>
  </div>
</body>
</html>
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "docs" / "diagrams").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def diag_dir(repo: Path) -> Path:
    return repo / "docs" / "diagrams"


def svg_ids(svg: str) -> list[str]:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(svg)
    return [e.get("id") for e in root.iter() if e.get("id")]


# ---------- extract_top_svg ----------


def test_extract_svg_on_own_line_preserves_indentation_relative_layout():
    html = f'<div>\n  <svg {NS}>\n    <rect id="a"/>\n  </svg>\n</div>'
    out = check_diagrams.extract_top_svg(html, "t.html")
    assert out == f'<svg {NS}>\n  <rect id="a"/>\n</svg>'


def test_extract_multiline_svg_with_multiline_attributes():
    out = check_diagrams.extract_top_svg(SAMPLE_HTML, "t.html")
    assert out.startswith('<svg id="demo-root"')
    assert out.endswith("</svg>")
    assert "示例架构图" in out
    assert "commented" not in out


@pytest.mark.parametrize(
    "template",
    [
        "<div>{svg}</div>",
        "<p>hi</p> {svg}",
        "<div><section>{svg}</section></div>",
        "<div>{svg}</div>\n<footer>tail</footer>",
    ],
    ids=["wrapper-same-line", "text-before", "nested-wrappers", "wrapper-then-trailing-content"],
)
def test_extract_svg_sharing_a_line_with_other_markup(template):
    """回归：<svg> 与其他标签同行时只能截取 <svg>…</svg>，不得带入外层标签。"""
    svg = f'<svg {NS}><rect id="a"/></svg>'
    out = check_diagrams.extract_top_svg(template.format(svg=svg), "t.html")
    assert out == svg


def test_extract_returns_first_of_multiple_svgs():
    html = f'<svg {NS}><g id="first"/></svg>\n<svg {NS}><g id="second"/></svg>'
    out = check_diagrams.extract_top_svg(html, "t.html")
    assert svg_ids(out) == ["first"]


def test_extract_keeps_nested_svg_inside_top_level():
    html = f'<svg {NS} id="outer"><svg id="inner"><g/></svg><rect id="after"/></svg>\n<svg id="second"/>'
    out = check_diagrams.extract_top_svg(html, "t.html")
    assert svg_ids(out) == ["outer", "inner", "after"]


def test_extract_ignores_svg_in_comment_script_and_style():
    html = (
        "<!-- <svg><a/></svg> -->\n"
        '<script>const s = "<svg><b/></svg>";</script>\n'
        "<style>/* <svg> */</style>\n"
        f'<svg {NS}><g id="real"/></svg>'
    )
    assert svg_ids(check_diagrams.extract_top_svg(html, "t.html")) == ["real"]


def test_extract_handles_gt_inside_quoted_attribute():
    html = f'<svg {NS} data-x="a>b"><g id="ok"/></svg>'
    assert svg_ids(check_diagrams.extract_top_svg(html, "t.html")) == ["ok"]


@pytest.mark.parametrize(
    ("html", "message"),
    [
        ("<div>no diagram</div>", "未找到完整的顶层"),
        ("", "未找到完整的顶层"),
        (f"<svg {NS}><rect/>", "未找到完整的顶层"),
        ("<!-- <svg></svg> -->", "未找到完整的顶层"),
        ("<svg><rect></svg>", "不是合法 XML"),
    ],
    ids=["no-svg", "empty", "unclosed", "only-in-comment", "malformed-xml"],
)
def test_extract_rejects_invalid_input(html, message):
    with pytest.raises(ValueError, match=message) as exc:
        check_diagrams.extract_top_svg(html, "demo.html")
    assert "demo.html" in str(exc.value)


# ---------- render_expected_svg ----------


def test_render_expected_svg_has_header_digest_and_is_stable(tmp_path):
    html = tmp_path / "d.html"
    html.write_text(SAMPLE_HTML, encoding="utf-8")
    first = check_diagrams.render_expected_svg(html, "docs/diagrams/d.html")
    assert first.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!-- Generated from docs/diagrams/d.html (sha256:')
    assert first.endswith("</svg>\n")
    assert check_diagrams.render_expected_svg(html, "docs/diagrams/d.html") == first

    html.write_text(SAMPLE_HTML.replace("lang=", "class='x' lang="), encoding="utf-8")
    assert check_diagrams.render_expected_svg(html, "docs/diagrams/d.html") != first


def test_render_expected_svg_ignores_crlf(tmp_path):
    lf = tmp_path / "lf.html"
    crlf = tmp_path / "crlf.html"
    lf.write_text(SAMPLE_HTML, encoding="utf-8", newline="\n")
    crlf.write_text(SAMPLE_HTML, encoding="utf-8", newline="\r\n")
    assert check_diagrams.render_expected_svg(lf, "x.html") == check_diagrams.render_expected_svg(crlf, "x.html")


# ---------- sync_diagrams / main ----------


def test_repository_diagrams_in_sync(capsys):
    assert check_diagrams.main(["--repo", str(REPO_ROOT)]) == 0, capsys.readouterr().err


def test_missing_diagrams_dir_is_ok(tmp_path):
    assert check_diagrams.sync_diagrams(tmp_path / "nope", tmp_path, build=False) == []


def test_missing_svg_is_reported(repo, diag_dir):
    (diag_dir / "demo.html").write_text(SAMPLE_HTML, encoding="utf-8")
    errs = check_diagrams.sync_diagrams(diag_dir, repo, build=False)
    assert len(errs) == 1
    assert "缺少导出产物" in errs[0]
    assert "docs/diagrams/demo.svg" in errs[0]


def test_build_then_check_passes_and_manual_edit_is_detected(repo, diag_dir, capsys):
    (diag_dir / "demo.html").write_text(SAMPLE_HTML, encoding="utf-8")
    assert check_diagrams.main(["--repo", str(repo), "--build"]) == 0
    assert "已导出 docs/diagrams/demo.svg" in capsys.readouterr().out
    assert check_diagrams.main(["--repo", str(repo)]) == 0

    svg = diag_dir / "demo.svg"
    svg.write_text(svg.read_text(encoding="utf-8") + "<!-- edit -->\n", encoding="utf-8")
    errs = check_diagrams.sync_diagrams(diag_dir, repo, build=False)
    assert len(errs) == 1
    assert "不同步" in errs[0]


def test_stale_svg_after_source_change_is_detected(repo, diag_dir):
    html = diag_dir / "demo.html"
    html.write_text(SAMPLE_HTML, encoding="utf-8")
    assert check_diagrams.main(["--repo", str(repo), "--build"]) == 0
    html.write_text(SAMPLE_HTML.replace("<title", "<!-- note --><title"), encoding="utf-8")
    assert any("不同步" in e for e in check_diagrams.sync_diagrams(diag_dir, repo, build=False))


def test_check_tolerates_crlf_in_committed_svg(repo, diag_dir):
    (diag_dir / "demo.html").write_text(SAMPLE_HTML, encoding="utf-8")
    assert check_diagrams.main(["--repo", str(repo), "--build"]) == 0
    svg = diag_dir / "demo.svg"
    svg.write_bytes(svg.read_bytes().replace(b"\n", b"\r\n"))
    assert check_diagrams.sync_diagrams(diag_dir, repo, build=False) == []


def test_orphan_svg_and_invalid_source_are_both_reported(repo, diag_dir):
    (diag_dir / "orphan.svg").write_text("<svg/>\n", encoding="utf-8")
    (diag_dir / "broken.html").write_text("<svg><rect></svg>", encoding="utf-8")
    errs = check_diagrams.sync_diagrams(diag_dir, repo, build=False)
    assert any("缺少对应的同名 .html" in e for e in errs)
    assert any("不是合法 XML" in e for e in errs)


def test_build_does_not_write_svg_for_invalid_source(repo, diag_dir):
    (diag_dir / "broken.html").write_text("<svg><rect></svg>", encoding="utf-8")
    assert check_diagrams.main(["--repo", str(repo), "--build"]) == 1
    assert not (diag_dir / "broken.svg").exists()


def test_main_reports_errors_on_stderr_with_nonzero_exit(repo, diag_dir, capsys):
    (diag_dir / "orphan.svg").write_text("<svg/>\n", encoding="utf-8")
    assert check_diagrams.main(["--repo", str(repo)]) == 1
    captured = capsys.readouterr()
    assert "错误：" in captured.err
    assert "通过" not in captured.out


def test_main_custom_dir(repo, tmp_path_factory, capsys):
    other = tmp_path_factory.mktemp("other")
    (other / "d.html").write_text(SAMPLE_HTML, encoding="utf-8")
    assert check_diagrams.main(["--repo", str(other), "--dir", str(other), "--build"]) == 0
    assert (other / "d.svg").is_file()
    assert check_diagrams.main(["--repo", str(other), "--dir", str(other)]) == 0
    assert "通过" in capsys.readouterr().out
