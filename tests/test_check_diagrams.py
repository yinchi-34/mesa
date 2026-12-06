import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_diagrams  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent

SAMPLE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<body>
  <!-- <svg><text>commented</text></svg> -->
  <div>
    <svg id="demo-root" viewBox="0 0 120 80" xmlns="http://www.w3.org/2000/svg"
         role="img" aria-labelledby="demo-title demo-desc">
      <title id="demo-title">示例架构图</title>
      <desc id="demo-desc">用于单元测试的最小架构图。</desc>
      <rect x="0" y="0" width="120" height="80" fill="#f5f5f5"/>
    </svg>
  </div>
</body>
</html>
"""


class CheckDiagramsTest(unittest.TestCase):
    def test_repository_diagrams_in_sync(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = check_diagrams.main(["--repo", str(REPO_ROOT)])
        self.assertEqual(rc, 0, buf.getvalue())

    def test_build_and_detect_manual_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            diag_dir = repo / "docs" / "diagrams"
            diag_dir.mkdir(parents=True)
            html_file = diag_dir / "demo.html"
            svg_file = diag_dir / "demo.svg"
            html_file.write_text(SAMPLE_HTML, encoding="utf-8")

            # 构建前缺少 .svg 应报错
            self.assertEqual(len(check_diagrams.sync_diagrams(diag_dir, repo, build=False)), 1)

            # 执行 --build 后同步检查通过
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_diagrams.main(["--repo", str(repo), "--build"]), 0)
                self.assertEqual(check_diagrams.main(["--repo", str(repo)]), 0)

            # 手改生成的 .svg 应被拦截
            svg_file.write_text(svg_file.read_text(encoding="utf-8") + "<!-- edit -->\n", encoding="utf-8")
            errs = check_diagrams.sync_diagrams(diag_dir, repo, build=False)
            self.assertTrue(any("不同步" in e for e in errs), errs)

    def test_detects_orphan_svg_and_invalid_xml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            diag_dir = repo / "docs" / "diagrams"
            diag_dir.mkdir(parents=True)
            (diag_dir / "orphan.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8")
            (diag_dir / "broken.html").write_text("<svg><rect></svg>", encoding="utf-8")

            errs = check_diagrams.sync_diagrams(diag_dir, repo, build=False)
            self.assertTrue(any("缺少对应的同名 .html" in e for e in errs), errs)
            self.assertTrue(any("不是合法 XML" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
