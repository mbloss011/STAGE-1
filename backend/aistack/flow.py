"""Flow control: who does what, and who may hand work to whom.

Prompts ask agents to stay in their lane; this module makes it hold. With ``Settings.flow.strict`` on:

* each role loses the tools that belong to another role (the Lead does not edit files, the Builder does
  not browse the web: research is the Researcher's job);
* ``delegate`` only reaches the roles in ``flow.routes`` for the caller's role;
* the Lead may queue only ``lead_direct_tasks`` tasks per turn; bigger work goes through ``plan_work``
  so the Planner, not the Lead, breaks it down;
* the Builder has a research budget: after ``research_budget`` read/search calls since its last write it
  is told to ask the Researcher, and after ``research_hard_limit`` the exploration tools refuse.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import FlowSettings
from .models import AgentProfile

# tools a role gives up under strict flow (another role owns that work)
ROLE_DENY: dict[str, set[str]] = {
    # the Lead coordinates: planning → Planner, research → Researcher, building → tasks / Builder
    "lead": {"write_file", "edit_file", "bash", "run_skill_script", "web_fetch"},
    # the Planner plans; it asks the Researcher instead of researching, and never queues tasks itself
    "planner": {"web_fetch", "create_task", "plan_work", "write_file", "edit_file", "bash"},
    # the Builder builds; research and planning belong to others
    "executor": {"web_fetch", "create_task", "plan_work"},
    "researcher": {"create_task", "plan_work", "write_file", "edit_file"},
    "tester": {"create_task", "plan_work", "web_fetch"},
    "evaluator": {"create_task", "plan_work", "delegate", "write_file", "edit_file"},
    "troubleshooter": {"create_task", "plan_work"},
    "specialist": {"plan_work"},
}

# tools only the lead uses
LEAD_ONLY = {"plan_work"}

EXPLORE = {"read_file", "grep", "list_files", "memory_search", "canvas_read", "canvas_list", "web_fetch"}
WRITES = {"write_file", "edit_file", "bash", "run_skill_script"}

ROLE_PURPOSE = {
    "lead": "coordinates the team and talks with the humans",
    "planner": "breaks work into small, verifiable tasks",
    "executor": "builds: writes code, runs commands",
    "researcher": "answers questions about the code, docs, APIs and the web",
    "tester": "writes and runs tests, validates that work actually behaves",
    "evaluator": "reviews finished work against the task",
    "troubleshooter": "diagnoses failures and stuck errors, fixes root causes",
    "specialist": "does specialist work (media, domain tasks)",
}


def denied(agent: AgentProfile, flow: FlowSettings) -> set[str]:
    """Tool names this agent may not use under the current flow settings."""
    out = set() if agent.role == "lead" else set(LEAD_ONLY)
    if not flow.strict:
        return out
    deny = set(ROLE_DENY.get(agent.role, set()))
    if agent.role == "lead" and flow.lead_hands_on:
        deny -= {"write_file", "edit_file", "bash", "run_skill_script"}
    if not flow.routes.get(agent.role):
        deny.add("delegate")
    return out | deny


def can_route(src: AgentProfile, dst: AgentProfile, flow: FlowSettings) -> bool:
    if not flow.strict:
        return True
    return dst.role in flow.routes.get(src.role, [])


def routes_text(agent: AgentProfile, team: list[AgentProfile], flow: FlowSettings) -> str:
    """The hand-off section of an agent's system prompt."""
    if not flow.strict:
        return ""
    targets = [a for a in team if a.enabled and a.id != agent.id and can_route(agent, a, flow)]
    lines = []
    if targets:
        lines.append("Hand-offs you may make with `delegate` (give a self-contained brief; they do not see your context):")
        lines += [f"- {a.name} ({a.role}): {ROLE_PURPOSE.get(a.role, a.description)}" for a in targets]
    rules = {
        "lead": "You coordinate; you do not build, research or plan multi-step work yourself. Anything with more "
                "than one step goes to `plan_work` (the Planner breaks it down and queues the tasks). Questions that "
                "need digging go to the Researcher. Answer quick questions from what you can read.",
        "planner": "Do not research in depth yourself: when a plan depends on facts you do not have, delegate a "
                   "specific question to the Researcher. Put open questions for the builder in each task's "
                   "`research` field so the Researcher answers them before the build starts.",
        "executor": "Stay on the build. If you need to understand an API, library, error or a large part of the "
                    "codebase, delegate a specific question to the Researcher instead of exploring yourself. If you "
                    "are stuck on the same error twice, hand it to the Troubleshooter. Testing beyond the task's "
                    "own checks belongs to the Tester.",
        "troubleshooter": "Fix the root cause. Delegate background research to the Researcher.",
        "tester": "Validate; do not rebuild the feature. Report failures precisely so the builder can fix them.",
    }.get(agent.role)
    if rules:
        lines.append(rules)
    return "\n".join(lines)


@dataclass
class FlowCounters:
    """Per-run counters for the soft and hard limits."""

    explore_since_write: int = 0
    direct_tasks: int = 0
    nudged: bool = False
    notes: list[str] = field(default_factory=list)


def before_tool(agent: AgentProfile, flow: FlowSettings, c: FlowCounters, tool: str) -> str | None:
    """Return an error message to refuse the call, or None to allow it."""
    if not flow.strict:
        return None
    if agent.role == "lead" and tool == "create_task":
        if c.direct_tasks >= flow.lead_direct_tasks:
            return ("ERROR: flow control: you already queued a task this turn. For work with several steps call "
                    "`plan_work` so the Planner breaks it down, sequences it and queues the tasks.")
        c.direct_tasks += 1
    if agent.role == "executor" and tool in EXPLORE and flow.research_hard_limit > 0 \
            and c.explore_since_write >= flow.research_hard_limit:
        return (f"ERROR: flow control: {c.explore_since_write} read/search calls without building. Delegate a "
                "specific question to the Researcher (it returns a summary), then build from its answer.")
    return None


def after_tool(agent: AgentProfile, flow: FlowSettings, c: FlowCounters, tool: str, result: str) -> str:
    if not flow.strict or agent.role != "executor":
        return result
    if tool in WRITES:
        c.explore_since_write, c.nudged = 0, False
    elif tool in EXPLORE:
        c.explore_since_write += 1
        if flow.research_budget > 0 and c.explore_since_write >= flow.research_budget and not c.nudged:
            c.nudged = True
            result += (f"\n\n[flow] You have made {c.explore_since_write} read/search calls since your last change. "
                       "If you are still working out how something works, delegate the question to the Researcher "
                       "and build from its report.")
    return result


ASSIGNABLE = ("executor", "researcher", "tester", "specialist")


async def tasks_from_plan(stack, tenant: str, project: str, specs: list, by: str, goal: str = "",
                          status: str = "pending", limit: int = 12) -> list:
    """Create tasks from a Planner's JSON. ``after`` holds 1-based positions of earlier tasks in the same list."""
    from .models import Task
    created: list[Task] = []
    for spec in specs[:limit]:
        if not isinstance(spec, dict) or not spec.get("title"):
            created.append(None)  # keep positions aligned for "after"
            continue
        assignee = ""
        if spec.get("assignee"):
            ag = await stack.agent(tenant, str(spec["assignee"]))
            assignee = ag.id if ag and ag.role in ASSIGNABLE else ""
        deps = []
        for n in spec.get("after") or []:
            try:
                i = int(n) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(created) and created[i] is not None:
                deps.append(created[i].id)
        t = Task(project=project, goal=goal, title=str(spec["title"])[:200],
                 description=str(spec.get("description", "")), verify=str(spec.get("verify") or ""),
                 research=str(spec.get("research") or ""), assignee=assignee, depends_on=deps,
                 status=status, source="planner", created_by=by)
        await stack.db.put(tenant, "task", t, project=project)
        await stack.emit(tenant, project, "task.created", {"task": t.id, "title": t.title, "goal": goal, "by": by},
                         agent=by, persist=True)
        created.append(t)
    return [t for t in created if t is not None]
