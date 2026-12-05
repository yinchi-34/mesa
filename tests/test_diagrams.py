import contextlib
import copy
import io
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import diagrams  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


class DiagramsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.style, self.tpl_text = diagrams.load_style(REPO_ROOT)
        arch_path = REPO_ROOT / "docs" / "diagrams" / "architecture.toml"
        self.manifest = tomllib.loads(arch_path.read_text(encoding="utf-8"))

    def test_repository_architecture_diagram_passes_static_gates(self) -> None:
        self.assertEqual(diagrams.check_manifest(REPO_ROOT, self.manifest, self.style, self.tpl_text), [])
        rendered = diagrams.compile_diagram(self.manifest, self.style, self.tpl_text)
        self.assertEqual(diagrams.check_sync(REPO_ROOT, self.manifest, rendered), [])
        self.assertEqual(diagrams.check_geometry(self.manifest, self.style, rendered), [])

    def test_manifest_detects_template_drift_and_invalid_relations(self) -> None:
        bad_style = copy.deepcopy(self.style)
        bad_style["tool"]["template_sha256"] = "0" * 64
        errs = diagrams.check_manifest(REPO_ROOT, self.manifest, bad_style, self.tpl_text)
        self.assertTrue(any("哈希不匹配" in e for e in errs), errs)

        bad_manifest = copy.deepcopy(self.manifest)
        bad_manifest["edges"][0]["direction"] = "unknown"
        bad_manifest["edges"][1]["target"] = "non-existent"
        errs = diagrams.check_manifest(REPO_ROOT, bad_manifest, self.style, self.tpl_text)
        self.assertTrue(any("direction" in e for e in errs), errs)
        self.assertTrue(any("不存在" in e for e in errs), errs)

    def test_manifest_detects_isolated_node_and_focal_budget(self) -> None:
        bad = copy.deepcopy(self.manifest)
        bad["diagram"].pop("doc_ref", None)
        bad["nodes"].append(
            {
                "id": "extra-focal",
                "zone": "layer-source",
                "treatment": "focal",
                "tag": "EXTRA",
                "name": "Extra",
                "sublabel": "测试节点",
                "x": 520,
                "y": 60,
                "width": 120,
                "height": 88,
            }
        )
        errs = diagrams.check_manifest(REPO_ROOT, bad, self.style, self.tpl_text)
        self.assertTrue(any("焦点组件" in e for e in errs), errs)
        self.assertTrue(any("孤立组件" in e for e in errs), errs)

    def test_sync_detects_manual_svg_edit_and_mermaid_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = Path(tmp)
            m = copy.deepcopy(self.manifest)
            m["diagram"]["svg_output"] = "docs/diagrams/architecture.svg"
            m["diagram"]["doc_ref"] = "docs/architecture.md"
            rendered = diagrams.compile_diagram(m, self.style, self.tpl_text)

            svg_file = tmp_repo / "docs" / "diagrams" / "architecture.svg"
            svg_file.parent.mkdir(parents=True, exist_ok=True)
            svg_file.write_text(rendered.standalone_svg + "<!-- manual edit -->\n", encoding="utf-8")

            doc_file = tmp_repo / "docs" / "architecture.md"
            doc_file.write_text("# 标题\n\n```mermaid\nflowchart TB\n```\n", encoding="utf-8")

            errs = diagrams.check_sync(tmp_repo, m, rendered)
            self.assertTrue(any("不一致" in e for e in errs), errs)
            self.assertTrue(any("mermaid" in e for e in errs), errs)
            self.assertTrue(any("未引用" in e for e in errs), errs)

    def test_geometry_detects_text_clipping_and_cjk_font_floor(self) -> None:
        bad = copy.deepcopy(self.manifest)
        bad["nodes"][0]["sublabel"] = "这是一段故意超长以触发节点容器水平裁切告警的说明文案测试"
        rendered = diagrams.compile_diagram(bad, self.style, self.tpl_text)
        errs = diagrams.check_geometry(bad, self.style, rendered)
        self.assertTrue(any("文本裁切风险" in e for e in errs), errs)

        low_cjk_style = copy.deepcopy(self.style)
        low_cjk_style["typography"]["node_sublabel_px"] = 9
        rendered_low = diagrams.compile_diagram(self.manifest, low_cjk_style, self.tpl_text)
        errs_low = diagrams.check_geometry(self.manifest, low_cjk_style, rendered_low)
        self.assertTrue(any("低于下限" in e for e in errs_low), errs_low)

    def test_geometry_detects_crossing_and_wrong_arrow_direction(self) -> None:
        # 构造反向离开端口（source_side = 'top' 但目标在正下方，导致从顶边向下穿过自身）
        bad_dir = copy.deepcopy(self.manifest)
        bad_dir["edges"][0]["source_side"] = "top"
        rendered_dir = diagrams.compile_diagram(bad_dir, self.style, self.tpl_text)
        errs_dir = diagrams.check_geometry(bad_dir, self.style, rendered_dir)
        self.assertTrue(any("箭头方向" in e for e in errs_dir), errs_dir)

        # 构造一条横穿垂直连线的正交边，验证连线交叉检测生效
        bad_cross = copy.deepcopy(self.manifest)
        bad_cross["edges"].append(
            {
                "id": "sweetwater-to-cradle-cross",
                "source": "sweetwater",
                "target": "cradle",
                "direction": "forward",
                "style": "default",
                "source_side": "top",
                "target_side": "top",
                "waypoints": [[330, 200], [914, 200]],
            }
        )
        rendered_cross = diagrams.compile_diagram(bad_cross, self.style, self.tpl_text)
        errs_cross = diagrams.check_geometry(bad_cross, self.style, rendered_cross)
        self.assertTrue(any("连线交叉" in e for e in errs_cross), errs_cross)

    def test_geometry_detects_title_crossing_zone_border(self) -> None:
        bad = copy.deepcopy(self.manifest)
        # 将连线标签强行移到区域上边框线上，验证压框/穿线检测生效
        bad["edges"][0]["label_gap"] = -14
        rendered = diagrams.compile_diagram(bad, self.style, self.tpl_text)
        errs = diagrams.check_geometry(bad, self.style, rendered)
        self.assertTrue(any("标签压框" in e or "标题穿线" in e or "间距不合规" in e for e in errs), errs)

    def test_cli_preview_and_check_skip_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "preview"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_prev = diagrams.main(["--repo", str(REPO_ROOT), "preview", "--out-dir", str(out_dir)])
                rc_chk = diagrams.main(["--repo", str(REPO_ROOT), "check", "--render", "never"])
            self.assertEqual(rc_prev, 0)
            self.assertEqual(rc_chk, 0)
            self.assertTrue((out_dir / "architecture.html").is_file())
            self.assertIn("[SKIP]", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
