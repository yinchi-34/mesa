import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import merge  # noqa: E402

PR = {
    "number": 12,
    "state": "open",
    "merged": False,
    "draft": False,
    "title": "两数之和",
    "head": {"ref": "feat/two-sum", "sha": "abc123"},
}


def ok(args, data=""):
    out = data if isinstance(data, str) else json.dumps(data)
    return subprocess.CompletedProcess(args, 0, out, "")


def lines(items):
    return "".join(json.dumps(i) + "\n" for i in items)


def fake_rest(pr=None, files=None, check_rounds=None, statuses=None, merge_code=0, delete_code=0):
    """假的 gh api：按路径返回预设结果。check_rounds 是每次轮询返回的 check run 列表。"""
    pr = pr or PR
    files = files if files is not None else [{"filename": "solution.go", "status": "modified"}]
    rounds = list(
        check_rounds if check_rounds is not None else [[{"name": "ci", "status": "completed", "conclusion": "success"}]]
    )
    calls = []

    def run(args):
        calls.append(list(args))
        assert args[0] == "api", f"REST 后端不应调用 gh {args[0]}"
        joined = " ".join(args)
        if "-X PUT" in joined:
            return subprocess.CompletedProcess(args, merge_code, "{}", "" if merge_code == 0 else "409 conflict")
        if "-X DELETE" in joined:
            return subprocess.CompletedProcess(args, delete_code, "", "" if delete_code == 0 else "422")
        if joined.endswith("/files --jq .[]"):
            return ok(args, lines(files))
        if "/check-runs" in joined:
            return ok(args, lines(rounds.pop(0) if len(rounds) > 1 else rounds[0]))
        if joined.endswith("/status"):
            return ok(args, {"state": "success", "statuses": statuses or []})
        if "/pulls/" in joined:
            return ok(args, pr)
        raise AssertionError(f"意外的 gh 调用：{args}")

    return run, calls


def backend(run, repo=None, **kw):
    return merge.RestBackend(run, repo, sleep=lambda s: None, interval=1, timeout=kw.pop("timeout", 10))


class RestMergeTest(unittest.TestCase):
    def merge(self, run, dry_run=False, allow_test_changes=False, repo=None, pr="12", **kw):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            merge.merge(pr, repo, dry_run, allow_test_changes=allow_test_changes, backend=backend(run, repo, **kw))

    def kinds(self, calls):
        return ["PUT" if "PUT" in c else "DELETE" if "DELETE" in c else c[-1] for c in calls]

    def test_merges_with_squash_and_head_sha(self):
        run, calls = fake_rest()
        self.merge(run)
        put = next(c for c in calls if "PUT" in c)
        self.assertIn("merge_method=squash", put)
        self.assertIn("sha=abc123", put, "合并必须锁定检查过的提交")
        self.assertTrue(any("DELETE" in c and c[-1].endswith("heads/feat/two-sum") for c in calls))

    def test_never_uses_graphql_commands(self):
        run, calls = fake_rest()
        self.merge(run)
        self.assertTrue(all(c[0] == "api" for c in calls))

    def test_waits_while_pending(self):
        pending = [{"name": "ci", "status": "in_progress", "conclusion": None}]
        done = [{"name": "ci", "status": "completed", "conclusion": "success"}]
        run, calls = fake_rest(check_rounds=[pending, pending, done])
        self.merge(run)
        self.assertEqual(sum("/check-runs" in " ".join(c) for c in calls), 3)
        self.assertTrue(any("PUT" in c for c in calls))

    def test_refuses_failed_check(self):
        run, calls = fake_rest(check_rounds=[[{"name": "ci", "status": "completed", "conclusion": "failure"}]])
        with self.assertRaises(merge.MergeRefused) as cm:
            self.merge(run)
        self.assertIn("ci", str(cm.exception))
        self.assertFalse(any("PUT" in c for c in calls))

    def test_refuses_failed_commit_status(self):
        run, calls = fake_rest(statuses=[{"context": "codex", "state": "failure"}])
        with self.assertRaises(merge.MergeRefused):
            self.merge(run)
        self.assertFalse(any("PUT" in c for c in calls))

    def test_skipped_and_neutral_count_as_passed(self):
        runs = [
            {"name": "a", "status": "completed", "conclusion": "skipped"},
            {"name": "b", "status": "completed", "conclusion": "neutral"},
        ]
        run, calls = fake_rest(check_rounds=[runs])
        self.merge(run)
        self.assertTrue(any("PUT" in c for c in calls))

    def test_refuses_when_no_checks_at_all(self):
        run, calls = fake_rest(check_rounds=[[]])
        with self.assertRaises(merge.MergeRefused):
            self.merge(run)
        self.assertFalse(any("PUT" in c for c in calls))

    def test_times_out(self):
        run, calls = fake_rest(check_rounds=[[{"name": "ci", "status": "queued", "conclusion": None}]])
        with self.assertRaises(merge.MergeRefused) as cm:
            self.merge(run, timeout=3)
        self.assertIn("超时", str(cm.exception))
        self.assertFalse(any("PUT" in c for c in calls))

    def test_refuses_draft_and_merged(self):
        for pr in ({**PR, "draft": True}, {**PR, "state": "closed", "merged": True}, {**PR, "state": "closed"}):
            with self.subTest(pr=pr):
                run, calls = fake_rest(pr=pr)
                with self.assertRaises(merge.MergeRefused):
                    self.merge(run)
                self.assertEqual(len(calls), 1)

    def test_refuses_modified_test_file_before_waiting(self):
        run, calls = fake_rest(files=[{"filename": "tests/test_a.py", "status": "modified"}])
        with self.assertRaises(merge.MergeRefused):
            self.merge(run)
        self.assertFalse(any("/check-runs" in " ".join(c) for c in calls))

    def test_allow_flag_merges_test_changes(self):
        run, calls = fake_rest(files=[{"filename": "tests/test_a.py", "status": "modified"}])
        self.merge(run, allow_test_changes=True)
        self.assertTrue(any("PUT" in c for c in calls))

    def test_dry_run_does_not_merge(self):
        run, calls = fake_rest()
        self.merge(run, dry_run=True)
        self.assertFalse(any("PUT" in c or "DELETE" in c for c in calls))

    def test_merge_conflict_refused(self):
        run, _ = fake_rest(merge_code=1)
        with self.assertRaises(merge.MergeRefused):
            self.merge(run)

    def test_branch_delete_failure_is_only_a_warning(self):
        run, calls = fake_rest(delete_code=1)
        self.merge(run)
        self.assertTrue(any("PUT" in c for c in calls))

    def test_repo_from_flag_and_url(self):
        run, calls = fake_rest()
        self.merge(run, repo="yinchi-34/leetcode-go")
        self.assertTrue(all("repos/yinchi-34/leetcode-go/" in " ".join(c) for c in calls))

        run, calls = fake_rest()
        self.merge(run, pr="https://github.com/yinchi-34/ai-practise/pull/12")
        self.assertTrue(all("repos/yinchi-34/ai-practise/" in " ".join(c) for c in calls))

    def test_placeholder_repo_when_unspecified(self):
        run, calls = fake_rest()
        self.merge(run)
        self.assertTrue(all("repos/{owner}/{repo}/" in " ".join(c) for c in calls))


class ParsePrTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(merge.parse_pr("12"), (12, None))
        self.assertEqual(merge.parse_pr("#12"), (12, None))
        self.assertEqual(merge.parse_pr("https://github.com/a/b/pull/7"), (7, "a/b"))
        with self.assertRaises(merge.MergeRefused):
            merge.parse_pr("feat/two-sum")


class PickBackendTest(unittest.TestCase):
    def test_explicit_choice_wins(self):
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "true"}):
            self.assertEqual(merge.pick_backend("cli"), "cli")
        self.assertEqual(merge.pick_backend("rest"), "rest")

    def test_auto(self):
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "true"}):
            self.assertEqual(merge.pick_backend("auto"), "rest")
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(merge.pick_backend("auto"), "cli")


if __name__ == "__main__":
    unittest.main()
