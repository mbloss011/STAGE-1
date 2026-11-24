"""The orchestrator: a deterministic state machine that coordinates the LLM agents.

Task lifecycle

    proposed ──approve──▶ pending ──(deps done)──▶ researching (researcher, when the task has questions)
                             ▲                        ──▶ active (builder) ──▶ testing (tester, when there is no
                             │                            verify command) ──▶ evaluating (verify + reviewer)
                             ▲                                          │pass        │fail
                             │                                          ▼            ▼
                             └──── retry (with feedback) ◀──── attempts left?    done
                                                                     │no
                                                                     ▼
                                       troubleshooting (troubleshooter) ──retry──▶ pending
                                                     │block                 │rounds exhausted
                    (troubleshooter is called after `troubleshoot_after` consecutive failures)
                                                     ▼                      ▼
                                          blocked (asks the user)        failed

A verify command's exit code outranks every model verdict.

Goals: when an active goal has no open tasks, the planner assesses progress and queues the next
1-3 tasks, declares the goal achieved, or pauses it with a question. Ideas: on a heartbeat the lead
brainstorms improvements into the inbox.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import gitwork, sandbox
from .agent import AgentRun
from .flow import tasks_from_plan
from .llm import parse_json
from .models import AgentProfile, Attempt, Goal, Idea, JournalEntry, Project, Session, Task, now
from .observability import TASK_TRANSITIONS

if TYPE_CHECKING:
    from .core import Stack

log = logging.getLogger("stage1.orchestrator")

OPEN = ("proposed", "pending", "researching", "active", "testing", "evaluating", "troubleshooting", "blocked")
WORKING = ("researching", "active", "testing", "evaluating", "troubleshooting")


class Orchestrator:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.running: dict[str, tuple[str, asyncio.Task]] = {}  # task id -> (tenant, asyncio task)
        self.task_sessions: dict[str, str] = {}  # session id -> task id
        self.task_tokens: dict[str, int] = {}  # task id -> tokens used by this process
        self.budget_stops: dict[str, str] = {}  # task id -> why a guard rail stopped it
        self._day_cache: tuple[float, int] = (0.0, 0)
        self.budget_paused: dict[str, bool] = {}
        self._limits_cache: dict[str, int] = {}
        self.planning: dict[str, asyncio.Task] = {}  # tenant -> planner task
        self.ideating: dict[str, asyncio.Task] = {}
        self._loop: asyncio.Task | None = None
        self.state = "starting"
        self.last_tick = 0.0
        self.shutting_down = False

    # ───────────────────────────────────────────── lifecycle
    async def start(self) -> None:
        for tenant in await self.stack.db.tenants():
            for t in await self.stack.db.list(tenant, "task", Task):
                if t.status in WORKING:  # interrupted by a crash: run again
                    t.status = "pending"
                    if t.attempts and not t.attempts[-1].finished:
                        t.attempts.pop()  # an interrupted attempt does not count against the budget
                    t.notes.append("(re-queued after a restart)")
                    await self.stack.db.put(tenant, "task", t, project=t.project)
            for g in await self.stack.db.list(tenant, "goal", Goal):
                if g.planning:
                    g.planning = False
                    await self.stack.db.put(tenant, "goal", g, project=g.project)
        self._loop = asyncio.create_task(self._run())
        self.state = "running"

    async def stop(self) -> None:
        self.state = "stopped"
        self.shutting_down = True
        if self._loop:
            self._loop.cancel()
        tasks = [t for _, t in self.running.values()] + list(self.planning.values()) + list(self.ideating.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=5)

    async def _run(self) -> None:
        while True:
            tick = 2.0
            try:
                for tenant in await self.stack.db.tenants():
                    s = await self.stack.settings(tenant)
                    tick = s.orchestrator.tick_seconds
                    if s.orchestrator.enabled:
                        await self.tick(tenant)
                self.last_tick = time.time()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must survive anything
                log.exception("orchestrator tick failed")
            await asyncio.sleep(tick)

    def status(self, tenant: str) -> dict:
        return {"state": self.state, "last_tick": self.last_tick,
                "running_tasks": [tid for tid, (t, _) in self.running.items() if t == tenant],
                "planning": tenant in self.planning, "ideating": tenant in self.ideating,
                "budget_paused": self.budget_paused.get(tenant, False)}

    # ───────────────────────────────────────────── guard rails
    def note_usage(self, sid: str, tokens: int) -> None:
        """Called for every model call: stops a task that has used more tokens than its limit allows."""
        tid = self.task_sessions.get(sid)
        if not tid:
            return
        self.task_tokens[tid] = used = self.task_tokens.get(tid, 0) + tokens
        st = self.running.get(tid)
        limit = self._limits_cache.get(st[0], 0) if st else 0
        if st and limit and used > limit and tid not in self.budget_stops:
            self.budget_stops[tid] = f"token limit reached ({used:,} > {limit:,} tokens)"
            st[1].cancel()

    async def tokens_today(self, tenant: str) -> int:
        ts, n = self._day_cache
        if time.time() - ts < 15:
            return n
        since = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        u = await self.stack.db.usage_summary(tenant, since)
        n = sum(r["prompt"] + r["completion"] for r in u["by_model"])
        self._day_cache = (time.time(), n)
        return n

    # ───────────────────────────────────────────── scheduling
    async def tick(self, tenant: str) -> None:
        full = await self.stack.settings(tenant)
        s = full.orchestrator
        self._limits_cache[tenant] = full.limits.task_tokens
        if full.limits.daily_tokens and await self.tokens_today(tenant) >= full.limits.daily_tokens:
            if not self.budget_paused.get(tenant):
                self.budget_paused[tenant] = True
                await self.stack.emit(tenant, None, "orchestrator.budget",
                                      {"text": f"Daily token limit ({full.limits.daily_tokens:,}) reached: new autonomous work is paused until tomorrow or the limit is raised."},
                                      agent="orchestrator", persist=True)
            return
        self.budget_paused[tenant] = False
        projects = {p.id: p for p in await self.stack.db.list(tenant, "project", Project) if not p.archived}
        tasks = [t for t in await self.stack.db.list(tenant, "task", Task) if t.project in projects]
        mine = [tid for tid, (t, _) in self.running.items() if t == tenant]
        slots = s.max_parallel_tasks - len(mine)
        if slots > 0:
            pending = sorted((t for t in tasks if t.status == "pending" and t.id not in self.running),
                             key=lambda t: (-t.priority, t.created))
            by_id = {t.id: t for t in tasks}
            for t in pending:
                if slots <= 0:
                    break
                if not await self._deps_ready(tenant, t, by_id):
                    continue
                agent = await self._pick_executor(tenant, t)
                if not agent:
                    continue
                self.running[t.id] = (tenant, asyncio.create_task(self._guard(tenant, t.id, agent, projects[t.project])))
                slots -= 1

        if tenant not in self.planning:
            goals = [g for g in await self.stack.db.list(tenant, "goal", Goal) if g.status == "active" and g.project in projects]
            for g in sorted(goals, key=lambda g: g.updated):
                if any(t.goal == g.id and t.status in OPEN for t in tasks):
                    continue
                today = time.strftime("%Y-%m-%d")
                if g.day != today:
                    g.day, g.tasks_today = today, 0
                if g.tasks_today >= s.goal_daily_tasks:
                    continue
                self.planning[tenant] = asyncio.create_task(self._plan_guard(tenant, g.id, projects[g.project]))
                break

        if tenant not in self.ideating and not mine and s.idea_interval_hours > 0:
            last = await self.stack.db.kv_get(f"ideas:last:{tenant}", 0)
            if time.time() - last > s.idea_interval_hours * 3600:
                await self.stack.db.kv_set(f"ideas:last:{tenant}", time.time())
                active = [p for p in projects.values() if any(t.project == p.id for t in tasks)]
                if active:
                    self.ideating[tenant] = asyncio.create_task(self._ideas_guard(tenant, active))

    async def _deps_ready(self, tenant: str, t: Task, by_id: dict[str, Task]) -> bool:
        """A task waits for the tasks it depends on; if one of them failed it is blocked for a human."""
        for dep in t.depends_on:
            d = by_id.get(dep)
            if d is None or d.status == "done":
                continue  # a deleted dependency does not hold the task forever
            if d.status in ("failed", "cancelled"):
                t.question = f"This task depends on “{d.title}”, which {d.status}. Retry that task, or resume this one to run it anyway."
                t.depends_on = [x for x in t.depends_on if x != dep]
                await self._set(tenant, t, "blocked", reason="dependency failed", question=t.question)
            return False
        return True

    async def _pick_executor(self, tenant: str, t: Task) -> AgentProfile | None:
        load: dict[str, int] = {}
        for tid, (tn, _) in self.running.items():
            if tn == tenant:
                task = await self.stack.db.get(tenant, "task", tid, Task)
                if task and task.assignee:
                    load[task.assignee] = load.get(task.assignee, 0) + 1
        if t.assignee:
            a = await self.stack.agent(tenant, t.assignee)
            if a and a.enabled:
                return a if load.get(a.id, 0) < a.max_concurrent else None
        execs = [a for a in await self.stack.agents(tenant) if a.enabled and a.role == "executor"]
        execs = [a for a in execs if load.get(a.id, 0) < a.max_concurrent]
        return min(execs, key=lambda a: load.get(a.id, 0)) if execs else None

    async def _set(self, tenant: str, t: Task, status: str, agent: str | None = None, **data: object) -> None:
        prev = t.status
        t.status = status  # type: ignore[assignment]
        t.updated = now()
        await self.stack.db.put(tenant, "task", t, project=t.project)
        TASK_TRANSITIONS.labels(status).inc()
        await self.stack.emit(tenant, t.project, "task.transition",
                              {"task": t.id, "title": t.title, "from": prev, "to": status, **data},
                              agent=agent or "orchestrator", persist=True)

    async def stop_task(self, tenant: str, tid: str) -> bool:
        entry = self.running.get(tid)
        if entry:
            entry[1].cancel()
            return True
        return False

    async def stop_session(self, sid: str) -> bool:
        tid = self.task_sessions.get(sid)
        return await self.stop_task("", tid) if tid else False

    # ───────────────────────────────────────────── one task, end to end
    async def _block(self, tenant: str, tid: str, why: str) -> None:
        t = await self.stack.db.get(tenant, "task", tid, Task)
        if t and t.status in WORKING:
            if t.attempts and not t.attempts[-1].finished:
                t.attempts[-1].finished, t.attempts[-1].verdict = now(), "stopped"
            t.question = f"Stopped by a guard rail: {why}. Raise the limit in Settings → Limits and re-run, or adjust the task."
            await self._set(tenant, t, "blocked", reason=why)

    async def _guard(self, tenant: str, tid: str, agent: AgentProfile, project: Project) -> None:
        try:
            minutes = (await self.stack.settings(tenant)).limits.task_minutes
            try:
                async with asyncio.timeout(minutes * 60 if minutes else None):
                    await self.run_task(tenant, tid, agent, project)
            except TimeoutError:
                await self._block(tenant, tid, f"time limit reached ({minutes} min)")
        except asyncio.CancelledError:
            t = await self.stack.db.get(tenant, "task", tid, Task)
            if tid in self.budget_stops:
                await self._block(tenant, tid, self.budget_stops.pop(tid))
            elif t and t.status in WORKING:
                if self.shutting_down:  # server restart: run the task again on the next start
                    if t.attempts and not t.attempts[-1].finished:
                        t.attempts.pop()
                    t.notes.append("(re-queued after a restart)")
                    await self._set(tenant, t, "pending", reason="server restart")
                else:
                    if t.attempts and not t.attempts[-1].finished:
                        t.attempts[-1].finished, t.attempts[-1].verdict = now(), "stopped"
                    await self._set(tenant, t, "cancelled", reason="stopped by user")
        except Exception as e:  # noqa: BLE001
            log.exception("task %s crashed", tid)
            t = await self.stack.db.get(tenant, "task", tid, Task)
            if t:
                t.result = f"orchestrator error: {e}"
                await self._set(tenant, t, "failed", error=str(e))
        finally:
            self.running.pop(tid, None)
            self.task_tokens.pop(tid, None)
            self.budget_stops.pop(tid, None)
            for sid, x in list(self.task_sessions.items()):
                if x == tid:
                    del self.task_sessions[sid]

    async def _session(self, tenant: str, t: Task, agent: AgentProfile) -> Session:
        s = await self.stack.session(tenant, t.session) if t.session else None
        if not s:
            s = Session(project=t.project, title=t.title, kind="task", agent=agent.id, ref=t.id)
            await self.stack.save_session(tenant, s)
            t.session = s.id
        self.task_sessions[s.id] = t.id
        return s

    def _brief(self, t: Task) -> str:
        parts = [f"# Task: {t.title}", t.description or "(no further description)"]
        if t.verify:
            parts.append(f"Success check: `{t.verify}` must exit 0. Run it yourself before you finish.")
        if t.findings:
            parts.append(f"## Research findings (from the Researcher; build from these instead of re-researching)\n"
                         f"{t.findings[:8000]}")
        if t.notes:
            parts.append("Notes from the team:\n" + "\n".join(f"- {n}" for n in t.notes))
        if t.attempts:
            last = t.attempts[-1]
            parts.append(f"This is attempt {len(t.attempts) + 1}. The previous attempt was rejected.")
            if last.feedback:
                parts.append(f"Feedback: {last.feedback}")
            if last.verify_exit not in (None, 0):
                parts.append(f"Verify exited {last.verify_exit}:\n```\n{last.verify_output[-3000:]}\n```")
        return "\n\n".join(parts)

    async def run_task(self, tenant: str, tid: str, agent: AgentProfile, project: Project) -> None:
        t = await self.stack.db.get(tenant, "task", tid, Task)
        if not t or t.status != "pending":
            return
        cfg = (await self.stack.settings(tenant)).orchestrator
        main_root = Path(project.path)
        wt: Path | None = None
        if cfg.git_isolation and await gitwork.usable(main_root):
            try:
                wt = await gitwork.ensure(main_root, self.stack.boot.home / "worktrees" / tenant, tid)
                project = project.model_copy(update={"path": str(wt)})  # agents, tests and verify all work in the worktree
            except RuntimeError as e:
                log.warning("git isolation unavailable for %s: %s", tid, e)
                wt = None
        if not t.assignee:
            t.assignee = agent.id
        session = await self._session(tenant, t, agent)
        settings = await self.stack.settings(tenant)
        fs = settings.flow

        # 0. research first, so the builder builds instead of digging
        if fs.research_stage and t.research.strip() and not t.findings and agent.role != "researcher":
            researcher = await self.stack.agent_by_role(tenant, "researcher")
            if researcher:
                await self._set(tenant, t, "researching", agent="orchestrator", to_agent=researcher.id, session=session.id)
                prompt = (f"# Research for the task: {t.title}\n\n{t.description}\n\n## Questions to answer\n{t.research}\n\n"
                          "A builder will implement this task from your answer alone. Give the facts it needs: files, "
                          "functions, APIs, commands, pitfalls, with sources. Do not implement the task.")
                findings, _ = await self._sub(tenant, project, session, researcher, f"Research: {t.title}", prompt)
                t = await self.stack.db.get(tenant, "task", tid, Task) or t
                t.findings = findings[:12000]
                await self.stack.db.put(tenant, "task", t, project=t.project)
        esc = settings.models.escalate.strip()
        if esc and cfg.escalate_after and len(t.attempts) >= cfg.escalate_after and agent.model != esc:
            agent = agent.model_copy(update={"model": esc})  # cheap model first, strong model once it is struggling
            t.notes.append(f"Escalated to {esc} after {len(t.attempts)} failed attempts.")
        attempt = Attempt(n=len(t.attempts) + 1, agent=agent.id)
        t.attempts.append(attempt)
        await self._set(tenant, t, "active", agent="orchestrator", to_agent=agent.id, attempt=attempt.n,
                        session=session.id)

        # 1. execute
        run = AgentRun(self.stack, tenant, project, session, agent)
        summary = await self.stack.runs.track(run, run.run(self._brief(t), from_agent="orchestrator"))
        t = await self.stack.db.get(tenant, "task", tid, Task) or t
        attempt = t.attempts[-1]
        attempt.summary = summary[:4000]
        if wt:
            await gitwork.commit_all(wt, f"{t.title} (attempt {attempt.n})")
            attempt.branch = gitwork.branch_name(tid)
            attempt.diff = await gitwork.diff_stat(main_root, wt, tid)

        # 2. test: the Tester validates work that has no mechanical check
        tester = await self.stack.agent_by_role(tenant, "tester") if fs.test_stage else None
        test_fail = ""
        if tester and not t.verify and agent.role not in ("tester", "researcher") and not summary.startswith("ERROR"):
            await self._set(tenant, t, "testing", agent=agent.id, to_agent=tester.id)
            test_fail, proposed = await self._test(tenant, t, project, session, tester, summary)
            t = await self.stack.db.get(tenant, "task", tid, Task) or t
            attempt = t.attempts[-1]
            if proposed and not t.verify:
                t.verify = proposed  # retries are now judged by a command, not a model
                t.notes.append(f"Tester added the verify command: {proposed}")

        # 3. verify (outranks every model verdict)
        await self._set(tenant, t, "evaluating", agent=agent.id, to_agent="reviewer")
        if t.verify:
            code, out = await sandbox.run((await self.stack.settings(tenant)).sandbox, Path(project.path),
                                          t.verify, cfg.verify_timeout)
            attempt.verify_exit, attempt.verify_output = code, out[-6000:]
            await self.stack.emit(tenant, t.project, "task.verify", {"task": t.id, "exit": code, "output": out[-1500:]},
                                  agent="orchestrator", persist=True)

        # 4. review (skipped when the Tester already found failures)
        if test_fail:
            verdict, feedback, lesson = "fail", f"Tester: {test_fail}", ""
        else:
            verdict, feedback, lesson = await self._review(tenant, t, project, session, summary)
        if t.verify and attempt.verify_exit is not None:
            if attempt.verify_exit != 0:
                verdict = "fail"
                feedback = feedback or f"verify command exited {attempt.verify_exit}"
            else:
                verdict = "pass"
        if summary.startswith("ERROR:"):
            verdict, feedback = "fail", summary
        attempt.verdict, attempt.feedback, attempt.finished = verdict, feedback, now()  # type: ignore[assignment]
        if lesson:
            await self.stack.memory.add(tenant, t.project, lesson, "lesson", by="reviewer")

        pr_url = ""
        if verdict == "pass" and wt and cfg.merge_mode == "pr":
            ok, out = await gitwork.open_pr(main_root, tid, t.title, f"{t.description}\n\n{summary[:3000]}\n\n---\nOpened by STAGE-1 (task {tid}).")
            if not ok:
                t.question = f"The task passed, but the pull request could not be opened: {out}. The branch {gitwork.branch_name(tid)} is kept."
                await self._set(tenant, t, "blocked", agent="orchestrator", reason="pull request failed")
                return
            pr_url = out.splitlines()[-1] if out else ""
            await gitwork.remove(main_root, wt, tid, delete_branch=False)
        elif verdict == "pass" and wt:
            ok, out = await gitwork.merge(main_root, tid, t.title)
            if not ok:
                t.question = (f"The task passed, but its branch {gitwork.branch_name(tid)} does not merge cleanly into the "
                              f"main folder:\n{out}\nResolve it (the branch is kept), then mark the task done or re-run it.")
                attempt.verdict = "fail"
                await self._set(tenant, t, "blocked", agent="orchestrator", reason="merge conflict")
                return
            await gitwork.remove(main_root, wt, tid, delete_branch=True)
        if verdict == "pass":
            t.result = summary[:4000] + (f"\n\nPull request: {pr_url}" if pr_url else "")
            await self._set(tenant, t, "done", agent="reviewer", feedback=feedback[:500])
            await self.stack.memory.add(tenant, t.project, f"Completed task: {t.title}. {summary[:300]}", "episode",
                                        by=agent.id)
            await self.stack.hooks.run(tenant, "task_done", {"task": t.model_dump(mode="json")}, str(main_root))
            if t.goal:
                await self._journal(tenant, t.goal, "progress", f"Task done: {t.title}")
            return

        # 5. troubleshoot early / retry / fail
        allowed = cfg.max_attempts + t.troubleshoot_rounds
        streak = len(t.attempts) - t.ts_mark  # failures since the troubleshooter last looked
        if t.troubleshoot_rounds < cfg.troubleshoot_rounds and (streak >= max(1, cfg.troubleshoot_after)
                                                                or len(t.attempts) >= allowed):
            await self._troubleshoot(tenant, t, project, session)
            return
        if len(t.attempts) < allowed:
            await self._set(tenant, t, "pending", agent="reviewer", reason="retry", feedback=feedback[:500])
            return
        t.result = f"Failed after {len(t.attempts)} attempts. Last feedback: {feedback}"
        if wt:  # drop the checkout, keep the branch so the work can be inspected
            await gitwork.remove(main_root, wt, tid, delete_branch=False)
        await self._set(tenant, t, "failed", agent="orchestrator", feedback=feedback[:500])
        if t.goal:
            await self._journal(tenant, t.goal, "progress", f"Task failed: {t.title} — {feedback[:200]}")

    async def _sub(self, tenant: str, project: Project, parent: Session, agent: AgentProfile, title: str,
                   prompt: str) -> tuple[str, Session]:
        sub = Session(project=project.id, title=title, kind="sub", agent=agent.id, parent=parent.id)
        await self.stack.save_session(tenant, sub)
        self.task_sessions[sub.id] = parent.ref
        run = AgentRun(self.stack, tenant, project, sub, agent, depth=1, parent_session=parent.id)
        return await self.stack.runs.track(run, run.run(prompt, from_agent="orchestrator")), sub

    async def _review(self, tenant: str, t: Task, project: Project, session: Session, summary: str) -> tuple[str, str, str]:
        reviewer = await self.stack.agent_by_role(tenant, "evaluator")
        a = t.attempts[-1]
        if not reviewer:
            return ("pass" if not summary.startswith("ERROR") else "fail"), "", ""
        prompt = (f"# Review this task\n\n## Task\n{t.title}\n\n{t.description}\n\n"
                  f"## Executor's report\n{summary[:6000]}\n\n")
        if a.diff:
            prompt += f"## Files changed (git diff --stat)\n```\n{a.diff[-3000:]}\n```\n\n"
        if t.test_report:
            prompt += f"## Tester's report\n{t.test_report[:3000]}\n\n"
        if t.verify:
            prompt += f"## Verify `{t.verify}` exited {a.verify_exit}\n```\n{a.verify_output[-3000:]}\n```\n\n"
        prompt += "Inspect the project as needed, then reply with ONLY the JSON verdict."
        text, _ = await self._sub(tenant, project, session, reviewer, f"Review: {t.title}", prompt)
        try:
            v = parse_json(text)
            verdict = "pass" if str(v.get("verdict", "")).lower() == "pass" else "fail"
            return verdict, str(v.get("feedback", ""))[:2000], str(v.get("lesson", ""))[:500]
        except (ValueError, AttributeError):
            low = text.lower()
            return ("pass" if "pass" in low and "fail" not in low else "fail"), text[:1500], ""

    async def _test(self, tenant: str, t: Task, project: Project, session: Session, tester: AgentProfile,
                    summary: str) -> tuple[str, str]:
        """Run the Tester. Returns (failures or "" when it passed, a proposed verify command or "")."""
        prompt = (f"# Validate this task\n\n## Task\n{t.title}\n\n{t.description}\n\n"
                  f"## Builder's report\n{summary[:6000]}\n\n"
                  "Check that it really works (run tests, write focused ones if there are none, run the code). "
                  "If one shell command can check this task from now on, put it in `verify`. Reply with ONLY the JSON.")
        text, _ = await self._sub(tenant, project, session, tester, f"Test: {t.title}", prompt)
        t2 = await self.stack.db.get(tenant, "task", t.id, Task)
        try:
            v = parse_json(text)
            if not isinstance(v, dict):
                raise ValueError("not an object")
        except ValueError:
            if t2:
                t2.test_report = text[:4000]
                await self.stack.db.put(tenant, "task", t2, project=t2.project)
            return "", ""  # an unreadable report does not fail the task; the reviewer still looks
        passed = str(v.get("verdict", "")).lower() == "pass"
        report = f"{'PASS' if passed else 'FAIL'} — {v.get('evidence', '')}\n{v.get('failures', '')}".strip()
        if t2:
            t2.test_report = report[:4000]
            await self.stack.db.put(tenant, "task", t2, project=t2.project)
        await self.stack.emit(tenant, t.project, "task.tested", {"task": t.id, "pass": passed, "report": report[:800]},
                              agent=tester.id, persist=True)
        proposed = str(v.get("verify") or "").strip()
        return ("" if passed else str(v.get("failures") or v.get("evidence") or "tests failed")[:2000]), proposed[:500]

    async def _troubleshoot(self, tenant: str, t: Task, project: Project, session: Session) -> None:
        ts = await self.stack.agent_by_role(tenant, "troubleshooter")
        t.troubleshoot_rounds += 1
        t.ts_mark = len(t.attempts)
        await self._set(tenant, t, "troubleshooting", agent="orchestrator", to_agent=ts.id if ts else "")
        if not ts:
            await self._set(tenant, t, "failed", agent="orchestrator", reason="no troubleshooter on the team")
            return
        history = "\n\n".join(
            f"### Attempt {a.n} by {a.agent}: {a.verdict}\nReport: {a.summary[:1500]}\nFeedback: {a.feedback}"
            + (f"\nVerify exit {a.verify_exit}:\n```\n{a.verify_output[-1500:]}\n```" if a.verify_exit is not None else "")
            for a in t.attempts)
        prompt = (f"# Task keeps failing: {t.title}\n\n{t.description}\n\n"
                  + (f"Verify command: `{t.verify}`\n\n" if t.verify else "") + f"## Attempts\n{history}\n\n"
                  "Diagnose the root cause. You may fix the environment or code directly. Then reply with ONLY the JSON.")
        text, _ = await self._sub(tenant, project, session, ts, f"Troubleshoot: {t.title}", prompt)
        t = await self.stack.db.get(tenant, "task", t.id, Task) or t
        try:
            v = parse_json(text)
        except ValueError:
            v = {"action": "retry", "guidance": text[:1500]}
        if str(v.get("action")) == "block":
            t.question = str(v.get("question") or v.get("diagnosis") or "The team needs your input.")[:1000]
            await self._set(tenant, t, "blocked", agent=ts.id, question=t.question)
            if t.goal:
                await self._journal(tenant, t.goal, "question", f"Blocked on “{t.title}”: {t.question}")
            return
        guidance = str(v.get("guidance") or "")
        diagnosis = str(v.get("diagnosis") or "")
        t.notes.append(f"Troubleshooter: {diagnosis} — {guidance}".strip(" —")[:2000])
        await self._set(tenant, t, "pending", agent=ts.id, reason="troubleshooter retry", diagnosis=diagnosis[:500])

    # ───────────────────────────────────────────── goals
    async def _journal(self, tenant: str, gid: str, kind: str, text: str) -> None:
        g = await self.stack.db.get(tenant, "goal", gid, Goal)
        if g:
            g.journal = (g.journal + [JournalEntry(kind=kind, text=text)])[-200:]  # type: ignore[arg-type]
            g.updated = now()
            await self.stack.db.put(tenant, "goal", g, project=g.project)
            await self.stack.emit(tenant, g.project, "changed", {"what": "goals", "id": gid})

    async def _plan_guard(self, tenant: str, gid: str, project: Project) -> None:
        try:
            await self.plan_goal(tenant, gid, project)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            log.exception("planning failed")
            g = await self.stack.db.get(tenant, "goal", gid, Goal)
            if g:
                g.status, g.question = "paused", f"Planning failed: {e}"
                g.planning = False
                await self.stack.db.put(tenant, "goal", g, project=g.project)
        finally:
            self.planning.pop(tenant, None)

    async def plan_goal(self, tenant: str, gid: str, project: Project) -> None:
        g = await self.stack.db.get(tenant, "goal", gid, Goal)
        planner = await self.stack.agent_by_role(tenant, "planner")
        if not g or not planner or g.status != "active":
            return
        cfg = (await self.stack.settings(tenant)).orchestrator
        today = time.strftime("%Y-%m-%d")
        if g.day != today:
            g.day, g.tasks_today = today, 0
        g.planning = True
        await self.stack.db.put(tenant, "goal", g, project=g.project)
        await self.stack.emit(tenant, g.project, "goal.planning", {"goal": g.id, "title": g.title}, agent=planner.id,
                              persist=True)
        session = next((s for s in await self.stack.db.list(tenant, "session", Session, project=g.project)
                        if s.kind == "goal" and s.ref == g.id), None)
        if not session:
            session = Session(project=g.project, title=f"Goal: {g.title}", kind="goal", agent=planner.id, ref=g.id)
            await self.stack.save_session(tenant, session)
        tasks = [t for t in await self.stack.db.list(tenant, "task", Task, project=g.project) if t.goal == g.id]
        team = "\n".join(f"- {a.name} ({a.role}): {a.description}" for a in await self.stack.agents(tenant)
                         if a.enabled and a.role in ("executor", "researcher", "tester", "specialist"))
        done = "\n".join(f"- [{t.status}] {t.title}" + (f" — {t.result[:200]}" if t.result else "") for t in tasks[-30:])
        journal = "\n".join(f"- ({e.kind}) {e.text}" for e in g.journal[-20:])
        budget = max(0, min(3, cfg.goal_daily_tasks - g.tasks_today))
        prompt = (
            f"# Goal: {g.title}\n\n## Vision\n{g.vision or '(none)'}\n\n## Success criteria\n"
            + ("\n".join(f"- {c}" for c in g.success) or "- (none given: infer sensible ones)")
            + f"\n\n## Tasks so far\n{done or '(none yet)'}\n\n## Journal\n{journal or '(empty)'}\n\n"
            f"## Team members who can take tasks\n{team}\n\n"
            "Look at the project as needed, assess progress against every criterion, then reply with ONLY this JSON:\n"
            '{"assessment": "...", "progress": 0-100, "status": "continue" | "achieved" | "ask", '
            '"question": "only for ask", "tasks": [{"title": "...", "description": "...", "verify": "shell command or empty", '
            '"research": "what must be found out first, or empty", "assignee": "teammate name or empty", '
            f'"after": [numbers of earlier tasks in this list that must finish first]}}]}}\n'
            f"Queue at most {budget} task(s); only tasks that are not already done.")
        run = AgentRun(self.stack, tenant, project, session, planner)
        text = await self.stack.runs.track(run, run.run(prompt, from_agent="orchestrator"))
        g = await self.stack.db.get(tenant, "goal", gid, Goal) or g
        g.planning = False
        try:
            v = parse_json(text)
            if not isinstance(v, dict):
                raise ValueError("not an object")
        except ValueError:
            g.status, g.question = "paused", "The planner's reply could not be parsed. Add a note and resume to try again."
            g.journal.append(JournalEntry(kind="info", text=f"Unparseable planner reply: {text[:300]}"))
            await self.stack.db.put(tenant, "goal", g, project=g.project)
            await self.stack.emit(tenant, g.project, "changed", {"what": "goals", "id": g.id})
            return
        try:
            g.progress = max(0, min(100, int(v.get("progress", g.progress))))
        except (TypeError, ValueError):
            pass
        if v.get("assessment"):
            g.journal.append(JournalEntry(kind="plan", text=str(v["assessment"])[:2000]))
        status = str(v.get("status", "continue"))
        created = 0
        if status == "achieved":
            g.status, g.progress = "achieved", 100
            g.journal.append(JournalEntry(kind="achieved", text="All success criteria met."))
            await self.stack.hooks.run(tenant, "goal_achieved", {"goal": g.model_dump(mode="json")}, project.path)
        elif status == "ask":
            g.status, g.question = "paused", str(v.get("question") or "The planner needs your input.")[:1000]
            g.journal.append(JournalEntry(kind="question", text=g.question))
        else:
            made = await tasks_from_plan(self.stack, tenant, g.project, list(v.get("tasks") or []), by=planner.id,
                                         goal=g.id, limit=budget)
            created = len(made)
            g.tasks_today += created
            if created == 0:
                g.status, g.question = "paused", "The planner queued no new tasks but did not declare the goal achieved. " \
                                                  "Add a note to steer it, then resume."
        g.updated = now()
        await self.stack.db.put(tenant, "goal", g, project=g.project)
        await self.stack.emit(tenant, g.project, "goal.planned",
                              {"goal": g.id, "title": g.title, "progress": g.progress, "status": g.status, "tasks": created},
                              agent=planner.id, persist=True)

    # ───────────────────────────────────────────── ideas
    async def _ideas_guard(self, tenant: str, projects: list[Project]) -> None:
        try:
            for p in projects:
                await self.brainstorm(tenant, p)
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001
            log.exception("brainstorm failed")
        finally:
            self.ideating.pop(tenant, None)

    async def brainstorm(self, tenant: str, project: Project, n: int = 3) -> list[Idea]:
        lead = await self.stack.agent_by_role(tenant, "lead")
        settings = await self.stack.settings(tenant)
        tasks = await self.stack.db.list(tenant, "task", Task, project=project.id)
        ideas = await self.stack.db.list(tenant, "idea", Idea, project=project.id)
        root = Path(project.path)
        tree = "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in root.iterdir() if not p.name.startswith(".")))[:3000] \
            if root.is_dir() else ""
        readme = next(((root / n_).read_text(errors="replace")[:3000] for n_ in ("README.md", "readme.md") if (root / n_).is_file()), "")
        prompt = (f"Project: {project.name}\n{project.description}\n\nFiles:\n{tree}\n\nREADME:\n{readme}\n\n"
                  f"Recent tasks:\n" + "\n".join(f"- [{t.status}] {t.title}" for t in tasks[-20:])
                  + "\n\nExisting ideas (do not repeat):\n" + "\n".join(f"- {i.title}" for i in ideas[-30:])
                  + f"\n\nPropose {n} valuable, concrete next steps. Reply with ONLY a JSON array of "
                    '{"title": "...", "detail": "why and how", "size": "task" | "goal"}.')
        res = await self.stack.llm.complete(settings, lead.model if lead else "@big", [
            {"role": "system", "content": "You are the team lead proposing improvements for a software project."},
            {"role": "user", "content": prompt}], temperature=0.7)
        try:
            items = parse_json(res.text)
        except ValueError:
            return []
        out = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("title"):
                continue
            idea = Idea(project=project.id, title=str(it["title"])[:200], detail=str(it.get("detail", ""))[:2000],
                        size="goal" if it.get("size") == "goal" else "task", by=lead.id if lead else "")
            await self.stack.db.put(tenant, "idea", idea, project=project.id)
            out.append(idea)
            if settings.orchestrator.auto_approve_ideas and idea.size == "task":
                idea.status = "promoted"
                await self.stack.db.put(tenant, "idea", idea, project=project.id)
                t = Task(project=project.id, title=idea.title, description=idea.detail, source="idea")
                await self.stack.db.put(tenant, "task", t, project=project.id)
        if out:
            await self.stack.emit(tenant, project.id, "ideas.new", {"count": len(out)}, agent=lead.id if lead else None,
                                  persist=True)
        return out
