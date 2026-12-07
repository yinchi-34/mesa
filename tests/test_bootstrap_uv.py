import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import bootstrap  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


class SyncPythonEnvTest(unittest.TestCase):
    def call(self, which, dry_run=False):
        out = io.StringIO()
        with (
            mock.patch.object(bootstrap.shutil, "which", return_value=which),
            mock.patch.object(bootstrap.subprocess, "run") as run,
            contextlib.redirect_stdout(out),
        ):
            bootstrap.sync_python_env(REPO, dry_run)
        return run, out.getvalue()

    def test_runs_locked_sync_in_repo(self):
        run, _ = self.call("/usr/bin/uv")
        run.assert_called_once_with(["/usr/bin/uv", "sync", "--locked"], cwd=REPO, check=True)

    def test_dry_run_only_prints(self):
        run, out = self.call("/usr/bin/uv", dry_run=True)
        run.assert_not_called()
        self.assertIn("[dry-run] uv sync --locked", out)

    def test_warns_when_uv_missing(self):
        run, out = self.call(None)
        run.assert_not_called()
        self.assertIn("找不到 uv", out)

    def test_sync_failure_propagates(self):
        with (
            mock.patch.object(bootstrap.shutil, "which", return_value="/usr/bin/uv"),
            mock.patch.object(bootstrap.subprocess, "run", side_effect=subprocess.CalledProcessError(2, "uv")),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            bootstrap.sync_python_env(REPO, False)


class ToolsTest(unittest.TestCase):
    def test_uv_is_checked_first(self):
        self.assertEqual(bootstrap.TOOLS[0][0], "uv")


if __name__ == "__main__":
    unittest.main()
