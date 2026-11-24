"""Git isolation for tasks: every task works on its own branch in its own worktree.

Parallel tasks no longer overwrite each other's files, the Reviewer sees a real diff, a failed task leaves
the main checkout untouched, and a passing task is merged back with a normal merge commit.
Only used when the project folder is a git repository with at least one commit.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path

IDENT = ["-c", "user.name=STAGE-1", "-c", "user.email=stage1@localhost", "-c", "commit.gpgsign=false"]
MAX_DIFF = 12_000


async def git(cwd: Path | str, *args: str, timeout: int = 60) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *IDENT, *args, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        return 124, "git timed out"
    return proc.returncode or 0, out.decode(errors="replace").strip()


async def usable(root: Path | str) -> bool:
    """A git repository with a commit to branch from, and git installed."""
    if not shutil.which("git") or not Path(root).is_dir():
        return False
    code, top = await git(root, "rev-parse", "--show-toplevel")
    if code != 0 or Path(top).resolve() != Path(root).resolve():
        return False  # a subfolder of a bigger repo: leave it alone
    code, _ = await git(root, "rev-parse", "--verify", "HEAD")
    return code == 0


def branch_name(tid: str) -> str:
    return "stage1/" + re.sub(r"[^A-Za-z0-9_.-]", "-", tid)


async def ensure(root: Path, base: Path, tid: str) -> Path:
    """Create (or reuse) the task's worktree under ``base``."""
    wt = base / re.sub(r"[^A-Za-z0-9_.-]", "-", tid)
    if (wt / ".git").exists():
        return wt
    base.mkdir(parents=True, exist_ok=True)
    code, common = await git(root, "rev-parse", "--git-common-dir")
    if code == 0:
        excl = (root / common if not Path(common).is_absolute() else Path(common)) / "info" / "exclude"
        excl.parent.mkdir(parents=True, exist_ok=True)
        if ".stage1/" not in (excl.read_text() if excl.exists() else ""):
            with excl.open("a") as f:
                f.write("\n.stage1/\n")
    code, out = await git(root, "worktree", "add", "-B", branch_name(tid), str(wt), "HEAD")
    if code != 0:
        raise RuntimeError(f"git worktree add failed: {out}")
    return wt


async def commit_all(wt: Path, message: str) -> bool:
    """Commit everything in the worktree; False when there was nothing to commit."""
    await git(wt, "add", "-A")
    code, _ = await git(wt, "diff", "--cached", "--quiet")
    if code == 0:
        return False
    code, out = await git(wt, "commit", "-m", message[:200])
    return code == 0


async def diff_stat(root: Path, wt: Path, tid: str) -> str:
    """What the task changed relative to where it branched from, committed or not."""
    await git(wt, "add", "-N", ".")
    code, base = await git(root, "merge-base", "HEAD", branch_name(tid))
    code, out = await git(wt, "diff", "--stat", base if code == 0 else "HEAD")
    return out[-MAX_DIFF:]


async def merge(root: Path, tid: str, title: str) -> tuple[bool, str]:
    """Merge the task branch into whatever is checked out in the main folder."""
    code, out = await git(root, "merge", "--no-ff", "-m", f"{title[:100]} ({tid})", branch_name(tid))
    if code != 0:
        await git(root, "merge", "--abort")
        return False, out[-2000:]
    return True, out[-500:]


async def open_pr(root: Path, tid: str, title: str, body: str) -> tuple[bool, str]:
    """Push the task branch to ``origin`` and open a pull request with the GitHub CLI. Returns (ok, url or error)."""
    if not shutil.which("gh"):
        return False, "the GitHub CLI (gh) is not installed"
    code, remote = await git(root, "remote", "get-url", "origin")
    if code != 0:
        return False, "this repository has no 'origin' remote"
    code, out = await git(root, "push", "-u", "origin", branch_name(tid), timeout=180)
    if code != 0:
        return False, f"git push failed: {out[-500:]}"
    proc = await asyncio.create_subprocess_exec(
        "gh", "pr", "create", "--head", branch_name(tid), "--title", title[:200], "--body", body[:6000],
        cwd=str(root), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL)
    try:
        out_b, _ = await asyncio.wait_for(proc.communicate(), 120)
    except TimeoutError:
        proc.kill()
        return False, "gh pr create timed out"
    text = out_b.decode(errors="replace").strip()
    return proc.returncode == 0, text[-500:]


async def remove(root: Path, wt: Path, tid: str, delete_branch: bool) -> None:
    await git(root, "worktree", "remove", "--force", str(wt))
    if wt.exists():
        shutil.rmtree(wt, ignore_errors=True)
        await git(root, "worktree", "prune")
    if delete_branch:
        await git(root, "branch", "-D", branch_name(tid))


def common_dir_of(cwd: Path) -> Path | None:
    """For a linked worktree, the main repository's .git directory (its object store and refs)."""
    dotgit = cwd / ".git"
    if not dotgit.is_file():
        return None
    m = re.match(r"gitdir:\s*(.+)", dotgit.read_text().strip())
    if not m:
        return None
    gd = Path(m.group(1)).resolve()  # <repo>/.git/worktrees/<name>
    return gd.parents[1] if gd.parent.name == "worktrees" else None
