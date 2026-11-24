"""Per-task git branches and worktrees."""

from __future__ import annotations

import subprocess
from pathlib import Path

from stage1.core import DEFAULT_TENANT as T
from stage1.models import Task
from stage1.orchestrator import Orchestrator


def sh(cwd: Path, *a: str) -> str:
    return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def make_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    sh(path, "git", "init", "-q", "-b", "main")
    (path / "base.txt").write_text("base\n")
    sh(path, "git", "add", "-A")
    sh(path, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")


async def run(stack, project, t):
    orch = Orchestrator(stack)
    agent = await orch._pick_executor(T, t)
    await orch.run_task(T, t.id, agent, project)
    return await stack.db.get(T, "task", t.id, Task)


async def test_passing_task_is_merged_and_worktree_removed(stack, project):
    make_repo(Path(project.path))
    t = Task(project=project.id, title="add file", verify="test -f new.txt")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "new.txt", "content": "x"})], "done")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    t = await run(stack, project, t)
    assert t.status == "done"
    assert (Path(project.path) / "new.txt").read_text() == "x"  # merged into main
    assert "new.txt" in t.attempts[-1].diff
    assert "stage1/" not in sh(Path(project.path), "git", "branch")  # branch cleaned up
    assert not list((stack.boot.home / "worktrees").rglob(".git"))
    assert "add file (t_" in sh(Path(project.path), "git", "log", "--oneline", "-3")


async def test_failing_task_leaves_main_untouched(stack, project):
    make_repo(Path(project.path))
    await stack.patch_settings(T, {"orchestrator": {"max_attempts": 1, "troubleshoot_rounds": 0}})
    t = Task(project=project.id, title="bad", verify="false")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "junk.txt", "content": "x"})], "done")
    stack.llm.script("Reviewer", '{"verdict": "fail", "feedback": "no"}')
    t = await run(stack, project, t)
    assert t.status == "failed"
    assert not (Path(project.path) / "junk.txt").exists()
    assert "stage1/" in sh(Path(project.path), "git", "branch")  # branch kept for inspection


async def test_merge_conflict_blocks_for_a_human(stack, project):
    root = Path(project.path)
    make_repo(root)
    t = Task(project=project.id, title="edit base", verify="true")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "base.txt", "content": "from task\n"})], "done")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    orch = Orchestrator(stack)
    agent = await orch._pick_executor(T, t)
    # main moves on while the task is in flight
    import stage1.gitwork as gw
    real = gw.merge

    async def conflicting(r, tid, title):
        (r / "base.txt").write_text("from main\n")
        sh(r, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "main edit")
        return await real(r, tid, title)

    gw.merge = conflicting
    try:
        await orch.run_task(T, t.id, agent, project)
    finally:
        gw.merge = real
    t = await stack.db.get(T, "task", t.id, Task)
    assert t.status == "blocked" and "merge" in t.question
    assert (root / "base.txt").read_text() == "from main\n"
    assert sh(root, "git", "status", "--porcelain") == ""


async def test_non_git_project_is_unaffected(stack, project):
    t = Task(project=project.id, title="plain", verify="test -f p.txt")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "p.txt", "content": "x"})], "done")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    t = await run(stack, project, t)
    assert t.status == "done" and (Path(project.path) / "p.txt").exists() and not t.attempts[-1].diff


async def test_pr_mode_pushes_branch_and_opens_pr(stack, project, tmp_path, monkeypatch):
    root = Path(project.path)
    make_repo(root)
    origin = tmp_path / "origin.git"
    sh(tmp_path, "git", "init", "-q", "--bare", str(origin))
    sh(root, "git", "remote", "add", "origin", str(origin))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "gh").write_text("#!/bin/sh\necho https://github.com/x/y/pull/7\n")
    (bin_ / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{__import__('os').environ['PATH']}")
    await stack.patch_settings(T, {"orchestrator": {"merge_mode": "pr"}})
    t = Task(project=project.id, title="feature", verify="test -f f.txt")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "f.txt", "content": "x"})], "done")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    t = await run(stack, project, t)
    assert t.status == "done" and "pull/7" in t.result
    assert not (root / "f.txt").exists()  # not merged locally
    assert "stage1/" in sh(origin, "git", "branch")  # pushed


async def test_pr_mode_without_remote_blocks(stack, project):
    make_repo(Path(project.path))
    await stack.patch_settings(T, {"orchestrator": {"merge_mode": "pr"}})
    t = Task(project=project.id, title="feature", verify="true")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", "done")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    t = await run(stack, project, t)
    assert t.status == "blocked" and "pull request" in t.question
