import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "paper"
sys.path.insert(0, str(TEMPLATE / "scripts"))

import check_papers  # noqa: E402

GOOD = (TEMPLATE / "papers" / "_template.md").read_text(encoding="utf-8")


class CheckPapersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "papers").mkdir()
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)

    def write(self, name: str, text: str) -> Path:
        path = Path("papers") / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_main(self, *args: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = check_papers.main(list(args))
        return code, err.getvalue()

    def test_template_passes_when_named_correctly(self):
        path = self.write("2026-smith-good-paper.md", GOOD)
        self.assertEqual(check_papers.check_file(path), [])

    def test_template_and_readme_are_skipped(self):
        self.write("_template.md", "no front matter")
        self.write("README.md", "# 说明")
        self.assertEqual(self.run_main(), (0, ""))

    def test_bad_file_name(self):
        path = self.write("Smith Paper.md", GOOD)
        self.assertTrue(any("文件名" in e for e in check_papers.check_file(path)))

    def test_missing_front_matter(self):
        path = self.write("2026-smith-x.md", "# 标题\n")
        self.assertIn("缺少 front matter", check_papers.check_file(path)[0])

    def test_unclosed_front_matter(self):
        path = self.write("2026-smith-x.md", "---\ntitle: a\n")
        self.assertIn("缺少 front matter", check_papers.check_file(path)[0])

    def test_empty_field_and_bad_status(self):
        text = GOOD.replace("url: https://arxiv.org/abs/0000.00000", "url:").replace("status: draft", "status: wip")
        errors = check_papers.check_file(self.write("2026-smith-x.md", text))
        self.assertIn("front matter 缺少字段或字段为空：url", errors)
        self.assertTrue(any(e.startswith("status 只能是") for e in errors))

    def test_year_mismatch(self):
        errors = check_papers.check_file(self.write("2025-smith-x.md", GOOD))
        self.assertTrue(any("不一致" in e for e in errors))

    def test_missing_section(self):
        text = GOOD.replace("## 局限", "## 不足")
        errors = check_papers.check_file(self.write("2026-smith-x.md", text))
        self.assertEqual(errors, ["缺少章节：## 局限"])

    def test_main_reports_failures_and_ignores_files_outside_papers(self):
        self.write("2026-smith-x.md", "# 无 front matter\n")
        Path("notes.md").write_text("anything", encoding="utf-8")
        code, err = self.run_main("papers/2026-smith-x.md", "notes.md")
        self.assertEqual(code, 1)
        self.assertIn("papers/2026-smith-x.md: 缺少 front matter", err)
        self.assertNotIn("notes.md:", err)


if __name__ == "__main__":
    unittest.main()
