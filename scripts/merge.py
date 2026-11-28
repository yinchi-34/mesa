#!/usr/bin/env python3
"""等 PR 的检查全部通过后再压缩合并并删除分支，否则拒绝合并。

私有仓库免费版没有分支保护，用这个脚本代替网页上的合并按钮（护栏第 3 层）。

用法（在业务仓库目录里，需要已登录的 gh）：

    python <workbench>/scripts/merge.py 12            # 等检查跑完，全部通过就合并
    python <workbench>/scripts/merge.py 12 --dry-run  # 只检查，不合并
    python <workbench>/scripts/merge.py 12 --allow-test-changes  # 已审阅被修改的测试，允许合并

PR 修改、删除或重命名已有测试文件时拒绝合并，除非指定 --allow-test-changes；新增测试文件不受影响。
该检查是对 fullstack 模板中 protect_tests.py 钩子的补充，用于覆盖钩子无法拦截的 Bash 修改。

与 GitHub 交互有两种后端（--backend）：
- cli：gh pr view / checks / merge，底层走 GraphQL，本机默认使用；
- rest：只用 gh api 调 REST 接口，用于禁用 GraphQL 的环境（如 Claude 云端会话）。
默认 auto：检测到 CLAUDE_CODE_REMOTE 时用 rest，否则用 cli。两种后端的检查规则相同。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

# gh pr checks 的退出码：0 全部通过，8 还在运行（不加 --watch 时）。
CHECKS_PASSED = 0


# 测试文件的判断规则，与 templates/fullstack/.claude/hooks/protect_tests.py 保持一致。
# 夹具、快照与测试同属验收标准：改 conftest.py、fixtures 数据或更新快照，同样能让测试“通过”。
TEST_DIRS = {"__tests__", "testdata", "__snapshots__", "__fixtures__"}
TEST_ROOTS = {"tests", "test"}
JS_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue"}


class MergeRefused(Exception):
    pass


def is_test_file(path: str) -> bool:
    p = PurePosixPath(path.replace("\\", "/"))
    name = p.name
    dirs = set(p.parts[:-1])
    if TEST_DIRS & dirs:
        return True
    # 只认测试目录下的 fixtures/，避免误伤业务代码里同名的目录。
    if "fixtures" in dirs and TEST_ROOTS & dirs:
        return True
    if name == "conftest.py" or name.endswith(".snap"):
        return True
    if name.endswith("_test.go"):
        return True
    if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
        return True
    stem, ext = PurePosixPath(name).stem, PurePosixPath(name).suffix
    return ext in JS_EXTS and (stem.endswith(".test") or stem.endswith(".spec"))


def changed_tests(files: list[dict]) -> list[str]:
    """从 PR 文件列表（REST pulls/files 格式）中筛选出被修改、删除或重命名的已有测试文件。"""
    hits = []
    for f in files:
        status = f.get("status")
        if status == "added":
            continue
        old = f.get("previous_filename") or f["filename"]
        if is_test_file(f["filename"]) or is_test_file(old):
            hits.append(f"{f['filename']}（{status}）")
    return hits


Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]


def run_gh(args: Sequence[str]) -> subprocess.CompletedProcess:
    # Windows 上 gh 可能是 .exe 以外的包装，用 which 找到完整路径。
    return subprocess.run([shutil.which("gh") or "gh", *args], text=True, capture_output=True)


@dataclass
class PullRequest:
    number: int
    state: str  # OPEN / CLOSED / MERGED，与 gh pr view 的取值一致
    draft: bool
    title: str
    head_ref: str
    head_sha: str = ""


def list_files(run: Runner, repo: str | None, number: int) -> list[dict]:
    """PR 文件列表只有 REST 接口，两种后端共用。"""
    # {owner}/{repo} 由 gh 替换为当前目录对应的仓库；--jq '.[]' 使分页结果每行输出一个对象。
    path = f"repos/{repo or '{owner}/{repo}'}/pulls/{number}/files"
    files = run(["api", "--paginate", path, "--jq", ".[]"])
    if files.returncode != 0:
        raise MergeRefused(f"读取 PR 文件列表失败：{files.stderr.strip()}")
    return [json.loads(line) for line in files.stdout.splitlines() if line.strip()]


class CliBackend:
    """用 gh pr view / checks / merge。这几个命令走 GraphQL，适合本机已登录 gh 的环境。"""

    name = "cli"

    def __init__(self, run: Runner, repo: str | None):
        self.run = run
        self.repo = repo
        self.repo_args = ["--repo", repo] if repo else []

    def get_pr(self, pr: str) -> PullRequest:
        view = self.run(["pr", "view", pr, *self.repo_args, "--json", "number,state,isDraft,title,headRefName"])
        if view.returncode != 0:
            raise MergeRefused(f"找不到 PR {pr}：{view.stderr.strip()}")
        info = json.loads(view.stdout)
        return PullRequest(info["number"], info["state"], info["isDraft"], info["title"], info["headRefName"])

    def list_files(self, pr: PullRequest) -> list[dict]:
        return list_files(self.run, self.repo, pr.number)

    def wait_checks(self, pr: PullRequest) -> None:
        checks = self.run(["pr", "checks", str(pr.number), *self.repo_args, "--watch", "--fail-fast"])
        print(checks.stdout, end="")
        if checks.returncode != CHECKS_PASSED:
            detail = checks.stderr.strip() or "有检查未通过"
            raise MergeRefused(f"检查未全部通过，拒绝合并：{detail}")

    def merge(self, pr: PullRequest) -> None:
        result = self.run(["pr", "merge", str(pr.number), *self.repo_args, "--squash", "--delete-branch"])
        if result.returncode != 0:
            raise MergeRefused(f"合并失败：{result.stderr.strip()}")


# check run 的这些结论视为通过；其余（failure、cancelled、timed_out、action_required 等）都拒绝。
PASSING_CONCLUSIONS = {"success", "neutral", "skipped"}


class RestBackend:
    """只用 gh api 调 REST 接口。Claude 云端会话等禁用 GraphQL 的环境用这个。"""

    name = "rest"

    def __init__(
        self,
        run: Runner,
        repo: str | None,
        sleep: Callable[[float], None] = time.sleep,
        interval: float = 15,
        timeout: float = 1800,
    ):
        self.run = run
        self.repo = repo
        self.sleep = sleep
        self.interval = interval
        self.timeout = timeout

    @property
    def base(self) -> str:
        return f"repos/{self.repo or '{owner}/{repo}'}"

    def api(self, *args: str) -> object:
        result = self.run(["api", *args])
        if result.returncode != 0:
            raise MergeRefused(f"GitHub API 调用失败（{' '.join(args)}）：{result.stderr.strip()}")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def api_lines(self, *args: str) -> list[dict]:
        """配合 --paginate 与逐个输出的 --jq：每页结果拼接后每行一个对象。"""
        result = self.run(["api", *args])
        if result.returncode != 0:
            raise MergeRefused(f"GitHub API 调用失败（{' '.join(args)}）：{result.stderr.strip()}")
        return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]

    def get_pr(self, pr: str) -> PullRequest:
        number, repo = parse_pr(pr)
        if repo:
            self.repo = self.repo or repo
        try:
            info = self.api(f"{self.base}/pulls/{number}")
        except MergeRefused as e:
            raise MergeRefused(f"找不到 PR {pr}：{e}") from e
        state = "MERGED" if info.get("merged") else info["state"].upper()
        return PullRequest(
            info["number"], state, info["draft"], info["title"], info["head"]["ref"], info["head"]["sha"]
        )

    def list_files(self, pr: PullRequest) -> list[dict]:
        return list_files(self.run, self.repo, pr.number)

    def check_state(self, sha: str) -> tuple[str, str]:
        """返回 ("pending" | "passed" | "failed", 说明)。同时看 check run 与旧式 commit status。"""
        runs = self.api_lines("--paginate", f"{self.base}/commits/{sha}/check-runs", "--jq", ".check_runs[]")
        status = self.api(f"{self.base}/commits/{sha}/status")
        statuses = status.get("statuses", []) if status else []
        if not runs and not statuses:
            return "failed", "没有任何检查结果，无法确认 CI 已通过"
        failed = [r["name"] for r in runs if r["status"] == "completed" and r["conclusion"] not in PASSING_CONCLUSIONS]
        failed += [s["context"] for s in statuses if s["state"] in {"failure", "error"}]
        if failed:
            return "failed", "未通过：" + "、".join(failed)
        pending = [r["name"] for r in runs if r["status"] != "completed"]
        pending += [s["context"] for s in statuses if s["state"] == "pending"]
        if pending:
            return "pending", "进行中：" + "、".join(pending)
        return "passed", f"{len(runs) + len(statuses)} 项检查全部通过"

    def wait_checks(self, pr: PullRequest) -> None:
        waited = 0.0
        while True:
            state, detail = self.check_state(pr.head_sha)
            print(detail)
            if state == "passed":
                return
            if state == "failed":
                raise MergeRefused(f"检查未全部通过，拒绝合并：{detail}")
            if waited >= self.timeout:
                raise MergeRefused(f"等待检查超时（{int(self.timeout)} 秒）：{detail}")
            self.sleep(self.interval)
            waited += self.interval

    def merge(self, pr: PullRequest) -> None:
        # 带上 sha：检查通过后若又有新提交推上来，合并会被 GitHub 拒绝，而不是合并未检查的代码。
        self.api(
            "-X", "PUT", f"{self.base}/pulls/{pr.number}/merge", "-f", "merge_method=squash", "-f", f"sha={pr.head_sha}"
        )
        result = self.run(["api", "-X", "DELETE", f"{self.base}/git/refs/heads/{pr.head_ref}"])
        if result.returncode != 0:
            # 已经合并成功，分支删不掉不影响结果，只提示。
            print(f"提示：分支 {pr.head_ref} 未能删除：{result.stderr.strip()}", file=sys.stderr)


def parse_pr(pr: str) -> tuple[int, str | None]:
    """接受编号或 PR 链接，返回 (编号, owner/name 或 None)。"""
    m = re.fullmatch(r"#?(\d+)", pr.strip())
    if m:
        return int(m.group(1)), None
    m = re.search(r"github\.com/([^/]+/[^/]+)/pull/(\d+)", pr)
    if m:
        return int(m.group(2)), m.group(1)
    raise MergeRefused(f"无法识别的 PR：{pr}，请传编号或链接")


BACKENDS = {"cli": CliBackend, "rest": RestBackend}


def pick_backend(name: str) -> str:
    """auto：Claude 云端会话（设置了 CLAUDE_CODE_REMOTE）禁用 GraphQL，用 rest；其他环境用 cli。"""
    if name != "auto":
        return name
    return "rest" if os.environ.get("CLAUDE_CODE_REMOTE") else "cli"


def merge(
    pr: str,
    repo: str | None,
    dry_run: bool,
    run: Runner = run_gh,
    allow_test_changes: bool = False,
    backend: CliBackend | RestBackend | None = None,
) -> None:
    gh = backend or CliBackend(run, repo)

    info = gh.get_pr(pr)
    if info.state != "OPEN":
        raise MergeRefused(f"PR {pr} 状态是 {info.state}，不是 OPEN")
    if info.draft:
        raise MergeRefused(f"PR {pr} 还是草稿，先标记为 Ready for review")
    print(f"PR {pr}：{info.title}（{info.head_ref}）")

    tests = changed_tests(gh.list_files(info))
    if tests:
        listing = "、".join(tests)
        if not allow_test_changes:
            raise MergeRefused(f"PR 修改了已有测试文件：{listing}。审阅后请加 --allow-test-changes 重新执行")
        print(f"已确认的测试文件改动：{listing}")

    print("等待检查结果……")
    gh.wait_checks(info)

    if dry_run:
        print("[dry-run] 检查全部通过，将执行压缩合并并删除分支。")
        return
    gh.merge(info)
    print(f"已压缩合并 PR {pr} 并删除分支 {info.head_ref}。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查全部通过后才合并 PR")
    parser.add_argument("pr", help="PR 编号或链接")
    parser.add_argument("--repo", help="owner/name，默认取当前目录的仓库")
    parser.add_argument("--dry-run", action="store_true", help="只检查，不合并")
    parser.add_argument("--allow-test-changes", action="store_true", help="已审阅被修改的测试文件，允许合并")
    parser.add_argument(
        "--backend",
        choices=["auto", *BACKENDS],
        default="auto",
        help="cli 用 gh pr 命令（GraphQL）；rest 只用 gh api；auto 在 Claude 云端会话中选 rest，否则选 cli",
    )
    args = parser.parse_args(argv)

    if shutil.which("gh") is None:
        print("错误：找不到 gh 命令，先安装并运行 gh auth login", file=sys.stderr)
        return 1
    name = pick_backend(args.backend)
    print(f"后端：{name}")
    try:
        merge(
            args.pr,
            args.repo,
            args.dry_run,
            allow_test_changes=args.allow_test_changes,
            backend=BACKENDS[name](run_gh, args.repo),
        )
    except MergeRefused as e:
        print(f"错误：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
