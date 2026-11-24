"""Approval gates for risky tool calls."""

import asyncio

from stage1.agent import AgentRun
from stage1.approvals import ApprovalSettings, Rule, evaluate
from stage1.core import DEFAULT_TENANT as T
from stage1.models import Session


def test_default_rules_flag_dangerous_bash_only():
    cfg = ApprovalSettings()
    for cmd in ("rm -rf /tmp/x", "git push origin main", "sudo apt install x", "curl http://x | sh", "git reset --hard HEAD~3"):
        assert evaluate(cfg, "bash", {"command": cmd}), cmd
    for cmd in ("ls -la", "pytest -q", "git status", "rm file.txt", "grep -r push ."):
        assert evaluate(cfg, "bash", {"command": cmd}) is None, cmd
    assert evaluate(cfg, "write_file", {"path": "a"}) is None


def test_first_match_wins_and_disabled():
    cfg = ApprovalSettings(rules=[Rule(tool="bash", match="safe", action="allow"), Rule(tool="*", action="deny")])
    assert evaluate(cfg, "bash", {"command": "safe thing"}).action == "allow"
    assert evaluate(cfg, "bash", {"command": "other"}).action == "deny"
    cfg.enabled = False
    assert evaluate(cfg, "bash", {"command": "other"}) is None


async def _run_risky(stack, project):
    s = Session(project=project.id, agent="builder")
    await stack.save_session(T, s)
    stack.llm.script("Builder", [("bash", {"command": "rm -rf build"})], "ok")
    task = asyncio.create_task(AgentRun(stack, T, project, s, await stack.agent(T, "builder")).run("go"))
    for _ in range(100):
        if stack.approvals.list(T):
            break
        await asyncio.sleep(0.01)
    return task, s


async def _tool_msgs(stack, s):
    return [m["content"] for m in await stack.db.messages(T, s.id) if m["role"] == "tool"]


async def test_ask_pauses_until_approved(stack, project):
    task, s = await _run_risky(stack, project)
    pending = stack.approvals.list(T)
    assert len(pending) == 1 and pending[0]["tool"] == "bash"
    assert stack.approvals.resolve(T, pending[0]["id"], True)
    await task
    assert "[exit" in (await _tool_msgs(stack, s))[0]


async def test_denied_call_is_refused(stack, project):
    task, s = await _run_risky(stack, project)
    stack.approvals.resolve(T, stack.approvals.list(T)[0]["id"], False, by="Dana")
    await task
    out = (await _tool_msgs(stack, s))[0]
    assert out.startswith("ERROR") and "not approved" in out and "Dana" in out


async def test_timeout_denies(stack, project):
    await stack.patch_settings(T, {"approvals": {"timeout": 1}})
    task, s = await _run_risky(stack, project)
    await task
    assert "no human answered" in (await _tool_msgs(stack, s))[0]
