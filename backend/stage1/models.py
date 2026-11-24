"""Domain models. Stored as JSON documents (see db.py)."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, Field

from .db import new_id


def now() -> float:
    return time.time()


class Project(BaseModel):
    id: str = Field(default_factory=lambda: new_id("p_"))
    name: str
    path: str
    description: str = ""
    instructions: str = ""  # standing instructions every agent in this project receives
    color: str = ""
    archived: bool = False
    default: bool = False
    created: float = Field(default_factory=now)


AgentRole = Literal["lead", "planner", "executor", "researcher", "tester", "evaluator", "troubleshooter", "specialist"]


class AgentProfile(BaseModel):
    """A member of the team. Built-in roles are wired into the orchestrator; any number of
    executors/specialists can be added and receive tasks by assignment or delegation."""

    id: str = Field(default_factory=lambda: new_id("a_"))
    name: str
    role: AgentRole = "specialist"
    description: str = ""
    model: str = "@big"  # "@big" / "@small" (settings roles) or "provider:model"
    system_prompt: str = ""
    tools: list[str] = Field(default_factory=lambda: ["*"])  # names or "*"; MCP tools match "mcp__*"
    color: str = "#6366f1"
    icon: str = "bot"
    enabled: bool = True
    builtin: bool = False
    max_steps: int = 40
    temperature: float = 0.3
    max_concurrent: int = 2
    created: float = Field(default_factory=now)


class Session(BaseModel):
    id: str = Field(default_factory=lambda: new_id("s_"))
    project: str
    title: str = "New chat"
    kind: Literal["chat", "task", "goal", "sub"] = "chat"  # sub = a delegation transcript
    agent: str = ""  # lead agent of this session
    ref: str = ""  # task / goal id for non-chat sessions
    parent: str = ""  # for sub sessions: the session that delegated
    created_by: str = ""  # member id of the human who opened it
    plan: list[dict] = Field(default_factory=list)  # todo list maintained by the agent
    created: float = Field(default_factory=now)
    updated: float = Field(default_factory=now)


TaskStatus = Literal["proposed", "pending", "researching", "active", "testing", "evaluating", "troubleshooting", "done", "failed", "blocked", "cancelled"]


class Attempt(BaseModel):
    n: int
    agent: str
    started: float = Field(default_factory=now)
    finished: float | None = None
    summary: str = ""
    verify_exit: int | None = None
    verify_output: str = ""
    verdict: Literal["pass", "fail", "error", "stopped", ""] = ""
    feedback: str = ""
    diff: str = ""  # files this task changed (git isolation), shown to the reviewer and on the board
    branch: str = ""


class Task(BaseModel):
    id: str = Field(default_factory=lambda: new_id("t_"))
    project: str
    title: str
    description: str = ""
    verify: str = ""  # shell command; exit code outranks every model verdict
    status: TaskStatus = "pending"
    assignee: str = ""  # agent id; empty = orchestrator picks an executor
    goal: str = ""
    source: Literal["user", "planner", "idea", "agent"] = "user"
    created_by: str = ""  # member id or agent id
    research: str = ""  # questions the Researcher answers before the build starts
    findings: str = ""  # the Researcher's answer, handed to the builder
    depends_on: list[str] = Field(default_factory=list)  # task ids that must be done first
    test_report: str = ""  # the Tester's last report
    ts_mark: int = 0  # attempts count when the troubleshooter last ran
    priority: int = 0
    attempts: list[Attempt] = Field(default_factory=list)
    troubleshoot_rounds: int = 0
    session: str = ""
    result: str = ""
    question: str = ""  # set when blocked: what the team needs from the user
    notes: list[str] = Field(default_factory=list)  # user steering
    created: float = Field(default_factory=now)
    updated: float = Field(default_factory=now)


class JournalEntry(BaseModel):
    ts: float = Field(default_factory=now)
    kind: Literal["plan", "progress", "question", "note", "achieved", "info"] = "info"
    text: str


class Goal(BaseModel):
    id: str = Field(default_factory=lambda: new_id("g_"))
    project: str
    title: str
    vision: str = ""
    success: list[str] = Field(default_factory=list)
    status: Literal["active", "paused", "achieved", "archived"] = "active"
    progress: int = 0
    question: str = ""
    journal: list[JournalEntry] = Field(default_factory=list)
    tasks_today: int = 0
    day: str = ""
    planning: bool = False
    created_by: str = ""
    created: float = Field(default_factory=now)
    updated: float = Field(default_factory=now)


class Idea(BaseModel):
    id: str = Field(default_factory=lambda: new_id("i_"))
    project: str
    title: str
    detail: str = ""
    size: Literal["task", "goal"] = "task"
    status: Literal["new", "promoted", "dismissed"] = "new"
    by: str = ""  # agent id or "user"
    created: float = Field(default_factory=now)


class Memory(BaseModel):
    id: str = Field(default_factory=lambda: new_id("m_"))
    project: str = ""  # "" = all projects of the tenant
    kind: Literal["fact", "lesson", "episode", "preference"] = "fact"
    text: str
    tags: list[str] = Field(default_factory=list)
    by: str = ""
    embedding: list[float] | None = None
    created: float = Field(default_factory=now)


class CanvasVersion(BaseModel):
    ts: float = Field(default_factory=now)
    by: str
    content: str


class CanvasDoc(BaseModel):
    id: str = Field(default_factory=lambda: new_id("c_"))
    project: str
    title: str
    kind: Literal["markdown", "html", "code"] = "markdown"
    content: str = ""
    by: str = ""
    versions: list[CanvasVersion] = Field(default_factory=list)
    created: float = Field(default_factory=now)
    updated: float = Field(default_factory=now)


class McpServer(BaseModel):
    id: str = Field(default_factory=lambda: new_id("mcp_"))
    name: str
    transport: Literal["stdio", "http"] = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class Hook(BaseModel):
    id: str = Field(default_factory=lambda: new_id("h_"))
    event: Literal["user_prompt", "pre_tool", "post_tool", "task_done", "goal_achieved", "stop"]
    matcher: str = "*"  # tool name glob for pre/post_tool
    command: str
    timeout: int = 30
    enabled: bool = True


MemberRole = Literal["owner", "admin", "member", "viewer"]


class Member(BaseModel):
    """A human on the workspace. Agents are the other half of the team (AgentProfile)."""

    id: str = Field(default_factory=lambda: new_id("u_"))
    name: str
    email: str = ""
    role: MemberRole = "member"
    color: str = "#38bdf8"
    hash: str = ""  # sha256 of the member's access token
    prefix: str = ""
    disabled: bool = False
    created: float = Field(default_factory=now)
    last_seen: float = 0.0
    expires: float = 0.0  # unix time after which the token stops working; 0 = never


class ApiKey(BaseModel):
    id: str = Field(default_factory=lambda: new_id("k_"))
    name: str
    tenant: str
    hash: str
    prefix: str
    created: float = Field(default_factory=now)
    expires: float = 0.0  # 0 = never
