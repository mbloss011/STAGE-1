"""Agent tools.

File tools are always confined to the project folder (symlink-safe). ``bash`` runs in the configured
sandbox. Team tools (``delegate``, ``create_task``, ``list_team``) are what make this a multi-agent
system: they hand work to other agents directly or through the orchestrator's queue.
"""

from __future__ import annotations

import asyncio
import fnmatch
import html
import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from . import documents, sandbox, vision
from .models import AgentProfile, CanvasDoc, CanvasVersion, Project, Session, Task, now

if TYPE_CHECKING:
    from .agent import AgentRun
    from .core import Stack


@dataclass
class ToolCtx:
    stack: Stack
    tenant: str
    project: Project
    session: Session
    agent: AgentProfile
    run: AgentRun
    call_id: str = ""

    @property
    def root(self) -> Path:
        return Path(self.project.path).resolve()

    def path(self, rel: str) -> Path:
        rel = (rel or ".").strip()
        p = (self.root / rel).resolve() if not os.path.isabs(rel) else Path(rel).resolve()
        if p != self.root and not str(p).startswith(str(self.root) + os.sep):
            raise PermissionError(f"{rel} is outside the project folder")
        return p

    def rel(self, p: Path) -> str:
        return str(p.relative_to(self.root)) if p != self.root else "."


Handler = Callable[[ToolCtx, dict], Awaitable[str]]


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    handler: Handler
    required: list[str] = field(default_factory=list)
    parallel_safe: bool = False
    writes: bool = False

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": self.required}}}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, params: dict, required: list[str] | None = None, parallel_safe: bool = False,
         writes: bool = False) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        REGISTRY[name] = Tool(name, description, params, fn, required or [], parallel_safe, writes)
        return fn
    return deco


def S(desc: str, **kw: Any) -> dict:
    return {"type": "string", "description": desc, **kw}


def I(desc: str, **kw: Any) -> dict:  # noqa: E743
    return {"type": "integer", "description": desc, **kw}


def allowed(patterns: list[str], name: str) -> bool:
    ok = False
    for p in patterns:
        if p.startswith("!"):
            if fnmatch.fnmatch(name, p[1:]):
                return False
        elif fnmatch.fnmatch(name, p):
            ok = True
    return ok


IGNORE_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build",
               ".next", ".stage1", ".idea", ".cache"}


# ───────────────────────────────────────────────────────────── files
@tool("list_files", "List files and folders in the project (recursive up to `depth`). Use `pattern` (glob) to filter.",
      {"path": S("folder relative to the project root", default="."), "pattern": S("glob such as *.py"),
       "depth": I("max depth (default 3)")}, parallel_safe=True)
async def list_files(ctx: ToolCtx, a: dict) -> str:
    base = ctx.path(a.get("path") or ".")
    if not base.exists():
        return f"ERROR: {a.get('path')} does not exist"
    depth = int(a.get("depth") or 3)
    pat = a.get("pattern")
    out: list[str] = []
    base_depth = len(base.parts)
    for dirpath, dirnames, filenames in os.walk(base):
        d = Path(dirpath)
        dirnames[:] = sorted(x for x in dirnames if x not in IGNORE_DIRS and not x.startswith("."))
        if len(d.parts) - base_depth >= depth:
            dirnames[:] = []
        for f in sorted(filenames):
            if pat and not fnmatch.fnmatch(f, pat):
                continue
            p = d / f
            try:
                size = p.stat().st_size
            except OSError:
                continue
            out.append(f"{ctx.rel(p)}  ({size} B)")
            if len(out) >= 500:
                out.append("… (truncated at 500 entries; narrow with path/pattern)")
                return "\n".join(out)
        if not pat:
            out.extend(f"{ctx.rel(d / x)}/" for x in dirnames if len(d.parts) - base_depth + 1 >= depth)
    return "\n".join(out) or "(empty)"


@tool("read_file", "Read a file. Text and code come back with line numbers; PDF, Word, PowerPoint, Excel, CSV and "
      "notebooks are converted to text; images and scanned PDF pages are OCR'd. Use offset/limit for long files, pages='3-5' for PDFs, sheet for Excel.",
      {"path": S("file path"), "offset": I("first line (1-based)"), "limit": I("number of lines (default 400)"),
       "pages": S("PDF page range"), "sheet": S("spreadsheet sheet name")}, ["path"], parallel_safe=True)
async def read_file(ctx: ToolCtx, a: dict) -> str:
    p = ctx.path(a["path"])
    if not p.is_file():
        return f"ERROR: {a['path']} is not a file"
    if p.suffix.lower() in (".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".ipynb", ".csv", ".tsv", ".zip") or vision.is_image(p):
        return await asyncio.to_thread(documents.extract, p, a.get("pages"), a.get("sheet"))
    if not documents.is_text(p):
        return f"[binary file {a['path']}, {p.stat().st_size} bytes]"
    lines = p.read_text(errors="replace").splitlines()
    off = max(1, int(a.get("offset") or 1))
    lim = int(a.get("limit") or 400)
    chunk = lines[off - 1: off - 1 + lim]
    body = "\n".join(f"{i:>5}\t{line}" for i, line in enumerate(chunk, off))
    more = f"\n… ({len(lines) - (off - 1 + lim)} more lines; continue with offset={off + lim})" if off - 1 + lim < len(lines) else ""
    return (body or "(empty file)") + more


# ───────────────────────────────────────────────────────────── vision
def _pages(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    out: list[int] = []
    for part in str(spec).split(","):
        a, _, b = part.strip().partition("-")
        if a.isdigit():
            out.extend(range(int(a), (int(b) if b.isdigit() else int(a)) + 1))
    return out[:30] or None


@tool("view_image", "Look at one or more images (PNG, JPG, WebP, GIF, BMP, TIFF) or rendered PDF pages with a vision "
      "model and answer a question about them: describe a screenshot or UI, read a chart, compare designs, check a "
      "render, find objects. Ask a specific question for the best answer.",
      {"path": S("image path, or several separated by commas"), "question": S("what you want to know"),
       "pages": S("for a PDF: pages to render, e.g. '1' or '2-3' (default 1)")}, ["path"], parallel_safe=True)
async def view_image(ctx: ToolCtx, a: dict) -> str:
    import tempfile
    paths = [ctx.path(x.strip()) for x in str(a["path"]).split(",") if x.strip()][:6]
    for p in paths:
        if not p.is_file():
            return f"ERROR: {ctx.rel(p)} is not a file"
        if not (vision.is_image(p) or p.suffix.lower() == ".pdf"):
            return f"ERROR: {ctx.rel(p)} is not an image or PDF"
    settings = await ctx.stack.settings(ctx.tenant)
    question = a.get("question") or "Describe this image in detail, including any visible text."
    with tempfile.TemporaryDirectory(prefix="stage1-view-") as d:
        imgs: list = []
        for p in paths:
            if p.suffix.lower() == ".pdf":
                if not vision.has_pdftoppm():
                    return "ERROR: pdftoppm (poppler-utils) is needed to view PDF pages"
                out_dir = Path(d) / f"{len(imgs)}-{p.stem}"
                out_dir.mkdir()
                imgs += await asyncio.to_thread(vision.render_pdf_pages, p, _pages(a.get("pages")) or [1], out_dir)
            else:
                imgs.append(p)
        try:
            answer = await vision.ask(ctx.stack.llm, settings, imgs[:8], question, on_usage=ctx.run._usage)
        except Exception as e:  # noqa: BLE001
            return (f"ERROR: the vision model ({vision.vision_ref(settings)}) failed: {e}. Pick a vision-capable model "
                    "in Settings → Vision, or use `ocr` for text only.")
    return f"[{vision.vision_ref(settings)} looked at {', '.join(ctx.rel(p) for p in paths)}]\n{answer}"


@tool("ocr", "Extract the text from an image or from PDF pages (scanned documents, screenshots, photos of receipts, "
      "whiteboards, forms). engine: 'tesseract' (fast, exact characters), 'model' (vision model: better on tables, "
      "layouts, handwriting) or 'auto'.",
      {"path": S("image or PDF path"), "pages": S("PDF pages, e.g. '1-3' (default 1)"),
       "engine": S("auto | tesseract | model", enum=["auto", "tesseract", "model"])}, ["path"], parallel_safe=True)
async def ocr_tool(ctx: ToolCtx, a: dict) -> str:
    p = ctx.path(a["path"])
    if not p.is_file():
        return f"ERROR: {a['path']} is not a file"
    if not (vision.is_image(p) or p.suffix.lower() == ".pdf"):
        return f"ERROR: {a['path']} is not an image or PDF"
    settings = await ctx.stack.settings(ctx.tenant)
    engine = a.get("engine") or None
    if engine == "tesseract" and not vision.has_tesseract():
        return "ERROR: tesseract is not installed; use engine='model'"
    try:
        return await vision.ocr(ctx.stack.llm, settings, p, _pages(a.get("pages")), engine, on_usage=ctx.run._usage)
    except Exception as e:  # noqa: BLE001
        return f"ERROR: OCR failed: {e}"


async def _notify_file(ctx: ToolCtx, rel: str) -> None:
    await ctx.stack.emit(ctx.tenant, ctx.project.id, "file.changed", {"path": rel, "agent": ctx.agent.id}, agent=ctx.agent.id)


@tool("write_file", "Create or overwrite a file with the given content (parent folders are created).",
      {"path": S("file path"), "content": S("full file content")}, ["path", "content"], writes=True)
async def write_file(ctx: ToolCtx, a: dict) -> str:
    p = ctx.path(a["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    existed = p.exists()
    p.write_text(a.get("content", ""))
    await _notify_file(ctx, ctx.rel(p))
    return f"{'updated' if existed else 'created'} {ctx.rel(p)} ({len(a.get('content', ''))} chars)"


@tool("edit_file", "Replace an exact snippet in a file. `old` must match exactly once unless replace_all is true.",
      {"path": S("file path"), "old": S("exact text to replace"), "new": S("replacement text"),
       "replace_all": {"type": "boolean", "description": "replace every occurrence"}}, ["path", "old", "new"], writes=True)
async def edit_file(ctx: ToolCtx, a: dict) -> str:
    p = ctx.path(a["path"])
    if not p.is_file():
        return f"ERROR: {a['path']} does not exist"
    text = p.read_text(errors="replace")
    n = text.count(a["old"])
    if n == 0:
        return "ERROR: `old` not found. Read the file again and copy the snippet exactly (whitespace included)."
    if n > 1 and not a.get("replace_all"):
        return f"ERROR: `old` occurs {n} times; include more context or set replace_all"
    p.write_text(text.replace(a["old"], a["new"]) if a.get("replace_all") else text.replace(a["old"], a["new"], 1))
    await _notify_file(ctx, ctx.rel(p))
    return f"edited {ctx.rel(p)} ({n if a.get('replace_all') else 1} replacement{'s' if n > 1 and a.get('replace_all') else ''})"


@tool("grep", "Search file contents with a regular expression. Returns file:line: text.",
      {"pattern": S("regular expression"), "path": S("folder or file (default project root)"),
       "glob": S("only files matching this glob, e.g. *.ts")}, ["pattern"], parallel_safe=True)
async def grep(ctx: ToolCtx, a: dict) -> str:
    try:
        rx = re.compile(a["pattern"])
    except re.error as e:
        return f"ERROR: bad regex: {e}"
    base = ctx.path(a.get("path") or ".")
    glob = a.get("glob")

    def scan() -> list[str]:
        hits: list[str] = []
        files = [base] if base.is_file() else []
        if base.is_dir():
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [x for x in dirnames if x not in IGNORE_DIRS and not x.startswith(".")]
                files.extend(Path(dirpath) / f for f in filenames if not glob or fnmatch.fnmatch(f, glob))
        for f in files:
            try:
                if f.stat().st_size > 2_000_000 or not documents.is_text(f):
                    continue
                for i, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{ctx.rel(f)}:{i}: {line.strip()[:240]}")
                        if len(hits) >= 200:
                            return hits + ["… (200 matches shown)"]
            except OSError:
                continue
        return hits

    hits = await asyncio.to_thread(scan)
    return "\n".join(hits) or "no matches"


@tool("bash", "Run a shell command in the project folder (sandboxed). Returns exit code and combined output. "
      "$HOME is private to the sandbox but ~/.local and ~/.cache persist between commands, so `pip install --user` "
      "and similar user-level installs stay available (including to verify commands).",
      {"command": S("bash command"), "timeout": I("seconds (default from settings, max 1800)")}, ["command"], writes=True)
async def bash(ctx: ToolCtx, a: dict) -> str:
    cfg = (await ctx.stack.settings(ctx.tenant)).sandbox
    timeout = min(int(a.get("timeout") or cfg.timeout), 1800)
    code, out = await sandbox.run(cfg, ctx.root, a["command"], timeout)
    await _notify_file(ctx, ".")
    return f"[exit {code}]\n{out}"


# ───────────────────────────────────────────────────────────── planning & memory
@tool("todo_write", "Replace your visible todo list for this conversation. Statuses: pending, active, done.",
      {"todos": {"type": "array", "items": {"type": "object", "properties": {
          "text": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "active", "done"]}},
          "required": ["text", "status"]}}}, ["todos"])
async def todo_write(ctx: ToolCtx, a: dict) -> str:
    todos = [{"text": str(t.get("text", ""))[:300], "status": t.get("status", "pending")} for t in a.get("todos", [])][:50]
    ctx.session.plan = todos
    await ctx.stack.touch_session(ctx.tenant, ctx.session.id, plan=todos)
    await ctx.stack.emit(ctx.tenant, ctx.project.id, "session.plan", {"session": ctx.session.id, "plan": todos})
    done = sum(t["status"] == "done" for t in todos)
    return f"todo list updated ({done}/{len(todos)} done)"


@tool("memory_search", "Search long-term memory (facts, lessons from past tasks, preferences).",
      {"query": S("what to look for")}, ["query"], parallel_safe=True)
async def memory_search(ctx: ToolCtx, a: dict) -> str:
    hits = await ctx.stack.memory.search(ctx.tenant, ctx.project.id, a["query"])
    return "\n".join(f"[{m.kind}] {m.text}" for m, _ in hits) or "no memories found"


@tool("memory_add", "Store a durable memory: a fact about the project, a lesson, or a user preference.",
      {"text": S("the memory, self-contained"), "kind": S("fact | lesson | preference", enum=["fact", "lesson", "preference"])},
      ["text"])
async def memory_add(ctx: ToolCtx, a: dict) -> str:
    m = await ctx.stack.memory.add(ctx.tenant, ctx.project.id, a["text"], a.get("kind") or "fact", by=ctx.agent.id)
    return f"remembered ({m.id})"


# ───────────────────────────────────────────────────────────── canvas
@tool("canvas_list", "List canvas documents in this project.", {}, parallel_safe=True)
async def canvas_list(ctx: ToolCtx, a: dict) -> str:
    docs = await ctx.stack.db.list(ctx.tenant, "canvas", CanvasDoc, project=ctx.project.id)
    return "\n".join(f"{d.id}  {d.title}  ({d.kind}, {len(d.content)} chars, by {d.by})" for d in docs) or "no canvas documents"


@tool("canvas_read", "Read a canvas document (includes the user's latest edits).", {"id": S("document id")}, ["id"],
      parallel_safe=True)
async def canvas_read(ctx: ToolCtx, a: dict) -> str:
    d = await ctx.stack.db.get(ctx.tenant, "canvas", a["id"], CanvasDoc)
    return f"# {d.title} ({d.kind})\n\n{d.content}" if d else "ERROR: no such document"


@tool("canvas_write", "Create a canvas document the user can see and edit (plans, specs, reports, HTML mockups), "
      "or replace one by id.", {"title": S("title"), "content": S("full content"),
                                "kind": S("markdown | html | code", enum=["markdown", "html", "code"]),
                                "id": S("existing document id to revise")}, ["content"])
async def canvas_write(ctx: ToolCtx, a: dict) -> str:
    d = await ctx.stack.db.get(ctx.tenant, "canvas", a["id"], CanvasDoc) if a.get("id") else None
    if d:
        d.versions = (d.versions + [CanvasVersion(by=d.by, content=d.content, ts=d.updated)])[-30:]
        d.content = a["content"]
        d.title = a.get("title") or d.title
        d.by, d.updated = ctx.agent.id, now()
    else:
        d = CanvasDoc(project=ctx.project.id, title=a.get("title") or "Untitled", kind=a.get("kind") or "markdown",
                      content=a["content"], by=ctx.agent.id)
    await ctx.stack.db.put(ctx.tenant, "canvas", d, project=ctx.project.id)
    await ctx.stack.emit(ctx.tenant, ctx.project.id, "canvas", {"id": d.id, "title": d.title, "session": ctx.session.id},
                         agent=ctx.agent.id, persist=True)
    return f"canvas document {d.id} saved: {d.title}"


# ───────────────────────────────────────────────────────────── web
_TAGS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


@tool("web_fetch", "Fetch a web page or API over HTTP(S) and return its text (HTML is stripped).",
      {"url": S("http(s) URL")}, ["url"], parallel_safe=True)
async def web_fetch(ctx: ToolCtx, a: dict) -> str:
    url = a["url"]
    if not url.startswith(("http://", "https://")):
        return "ERROR: only http(s) URLs"
    try:
        r = await ctx.stack.llm.client.get(url, timeout=30, follow_redirects=True,
                                           headers={"user-agent": "Mozilla/5.0 (compatible; STAGE-1/1.1)"})
    except httpx.HTTPError as e:
        return f"ERROR: {e}"
    ct = r.headers.get("content-type", "")
    text = r.text
    if "html" in ct:
        text = html.unescape(_TAGS.sub(" ", text))
        text = re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t]+", " ", text)).strip()
    return f"[{r.status_code} {ct}]\n{text[:40000]}"


# ───────────────────────────────────────────────────────────── team
@tool("list_team", "List the agents on the team with their roles and what they are good at.", {}, parallel_safe=True)
async def list_team(ctx: ToolCtx, a: dict) -> str:
    return "\n".join(f"- {x.name} (id {x.id}, {x.role}): {x.description}" for x in await ctx.stack.agents(ctx.tenant)
                     if x.enabled)


@tool("delegate", "Hand a self-contained brief to a teammate and wait for their report. Several delegate calls in one "
      "turn run in parallel. Teammates do not see your conversation: include all context they need.",
      {"agent": S("teammate name or id"), "task": S("the brief: goal, context, constraints, expected output")},
      ["agent", "task"], parallel_safe=True)
async def delegate(ctx: ToolCtx, a: dict) -> str:
    from . import flow
    target = await ctx.stack.agent(ctx.tenant, a["agent"])
    if not target or not target.enabled:
        return f"ERROR: no enabled teammate named {a['agent']!r}. Use list_team."
    if target.id == ctx.agent.id:
        return "ERROR: you cannot delegate to yourself"
    if ctx.run.depth >= 2:
        return "ERROR: delegation depth limit reached; do this yourself"
    fs = (await ctx.stack.settings(ctx.tenant)).flow
    if not flow.can_route(ctx.agent, target, fs):
        if target.role == "planner" and ctx.agent.role == "lead":
            return "ERROR: flow control: planning goes through `plan_work`, which runs the Planner and queues its tasks."
        ok = [x.name for x in await ctx.stack.agents(ctx.tenant)
              if x.enabled and x.id != ctx.agent.id and flow.can_route(ctx.agent, x, fs)]
        return (f"ERROR: flow control: a {ctx.agent.role} does not hand work to the {target.role} role. "
                f"You can delegate to: {', '.join(ok) or 'nobody'}.")
    return await ctx.run.delegate(target, a["task"], ctx.call_id)


@tool("create_task", "Queue one task for the team. The orchestrator runs research (if any), assigns it to a builder, "
      "verifies, tests and reviews it, and retries or escalates on failure. For work with several steps use plan_work.",
      {"title": S("short imperative title"), "description": S("what done looks like, with context"),
       "verify": S("shell command whose exit code 0 proves success (optional)"),
       "research": S("questions the Researcher must answer before the build starts (optional)"),
       "assignee": S("teammate name (optional)")}, ["title"])
async def create_task(ctx: ToolCtx, a: dict) -> str:
    assignee = ""
    if a.get("assignee"):
        ag = await ctx.stack.agent(ctx.tenant, a["assignee"])
        assignee = ag.id if ag else ""
    t = Task(project=ctx.project.id, title=a["title"][:200], description=a.get("description", ""),
             verify=a.get("verify", ""), research=a.get("research", ""), assignee=assignee, source="agent",
             created_by=ctx.agent.id)
    await ctx.stack.db.put(ctx.tenant, "task", t, project=ctx.project.id)
    await ctx.stack.emit(ctx.tenant, ctx.project.id, "task.created",
                         {"task": t.id, "title": t.title, "by": ctx.agent.id}, agent=ctx.agent.id, persist=True)
    return f"queued task {t.id}: {t.title}"


PLAN_FORMAT = (
    "Reply with ONLY this JSON:\n"
    '{"summary": "the approach in two or three sentences", "tasks": [{"title": "...", "description": "what done '
    'looks like", "verify": "shell command or empty", "research": "what must be found out first, or empty", '
    '"assignee": "teammate name or empty", "after": [numbers of earlier tasks in this list that must finish first]}]}')


@tool("plan_work", "Hand an objective to the Planner. It studies the project, breaks the work into ordered, verifiable "
      "tasks (research and test steps included) and the orchestrator queues and runs them. Use this instead of "
      "planning multi-step work yourself.",
      {"objective": S("what should be true when the work is done"),
       "context": S("everything relevant you know: constraints, the humans' preferences, files, decisions")},
      ["objective"])
async def plan_work(ctx: ToolCtx, a: dict) -> str:
    from .flow import tasks_from_plan
    from .llm import parse_json
    planner = await ctx.stack.agent_by_role(ctx.tenant, "planner")
    if not planner:
        return "ERROR: there is no enabled Planner on the team; queue the work with create_task"
    fs = (await ctx.stack.settings(ctx.tenant)).flow
    team = "\n".join(f"- {x.name} ({x.role}): {x.description}" for x in await ctx.stack.agents(ctx.tenant)
                     if x.enabled and x.role in ("executor", "researcher", "tester", "specialist"))
    brief = (f"# Objective\n{a['objective']}\n\n## Context from {ctx.agent.name}\n{a.get('context') or '(none)'}\n\n"
             f"## Team members who can take tasks\n{team}\n\n"
             "Study the project as needed (delegate open questions to the Researcher), then plan at most 12 small "
             "tasks. " + PLAN_FORMAT)
    text, sub = await ctx.run.delegate(planner, brief, ctx.call_id, wrap=False)
    try:
        plan = parse_json(text)
        if not isinstance(plan, dict):
            raise ValueError("not an object")
    except ValueError:
        return f"ERROR: the Planner's reply was not a plan (transcript {sub}). Its reply:\n{text[:3000]}"
    created = await tasks_from_plan(ctx.stack, ctx.tenant, ctx.project.id, plan.get("tasks") or [], by=planner.id,
                                    status="proposed" if fs.plans_need_approval else "pending", limit=12)
    if not created:
        return f"The Planner queued no tasks. Its assessment: {plan.get('summary', '')}"
    lines = [f"- {t.id}: {t.title}" + (f" (after {', '.join(t.depends_on)})" if t.depends_on else "")
             + (" [research first]" if t.research else "") for t in created]
    state = "proposed: a human must approve them on the Board" if fs.plans_need_approval else "queued"
    return (f"Planner's approach: {plan.get('summary', '')}\n\n{len(created)} task(s) {state} "
            f"(transcript {sub}):\n" + "\n".join(lines))


# ───────────────────────────────────────────────────────────── skills
@tool("load_skill", "Load a skill's instructions and the list of its bundled files.", {"name": S("skill name")}, ["name"],
      parallel_safe=True)
async def load_skill(ctx: ToolCtx, a: dict) -> str:
    s = ctx.stack.skills.get(a["name"], ctx.project.path)
    if not s:
        return f"ERROR: no skill {a['name']!r}"
    files = s.files()
    idx = "\n".join(f"- {f}" for f in files) if files else "(no bundled files)"
    return f"# Skill: {s.name}\n\n{s.body}\n\n## Bundled files (read_skill_file / run_skill_script)\n{idx}"


@tool("read_skill_file", "Read a file bundled with a skill (references, templates).",
      {"skill": S("skill name"), "path": S("path inside the skill")}, ["skill", "path"], parallel_safe=True)
async def read_skill_file(ctx: ToolCtx, a: dict) -> str:
    s = ctx.stack.skills.get(a["skill"], ctx.project.path)
    if not s:
        return f"ERROR: no skill {a['skill']!r}"
    p = ctx.stack.skills.safe_path(s, a["path"])
    return await asyncio.to_thread(documents.extract, p) if p.is_file() else "ERROR: no such file"


@tool("run_skill_script", "Run a script bundled with a skill, in the sandbox, with the project as working directory.",
      {"skill": S("skill name"), "script": S("path inside the skill, e.g. scripts/fill.py"), "args": S("arguments")},
      ["skill", "script"], writes=True)
async def run_skill_script(ctx: ToolCtx, a: dict) -> str:
    s = ctx.stack.skills.get(a["skill"], ctx.project.path)
    if not s:
        return f"ERROR: no skill {a['skill']!r}"
    p = ctx.stack.skills.safe_path(s, a["script"])
    if not p.is_file():
        return "ERROR: no such script"
    interp = {".py": "python3", ".sh": "bash", ".js": "node", ".ts": "npx tsx", ".rb": "ruby"}.get(p.suffix, "")
    cmd = f"{interp} {json.dumps(str(p))} {a.get('args', '')}".strip()
    cfg = (await ctx.stack.settings(ctx.tenant)).sandbox
    code, out = await sandbox.run(cfg, ctx.root, cmd, extra_ro=[s.path], env={"SKILL_DIR": str(s.path)})
    return f"[exit {code}]\n{out}"


def toolset(stack: Stack, tenant: str, agent: AgentProfile, disabled: set[str] | None = None,
            force: set[str] | None = None) -> dict[str, Tool]:
    """The tools this agent may use: built-ins and MCP tools, filtered by the profile's patterns.
    ``disabled`` always wins; ``force`` adds tools the flow policy grants regardless of the profile."""
    out = {n: t for n, t in REGISTRY.items()
           if (allowed(agent.tools, n) or n in (force or ())) and n not in (disabled or ())}
    for full, spec, conn in stack.mcp.tools(tenant):
        if not allowed(agent.tools, full):
            continue

        async def call(ctx: ToolCtx, a: dict, _conn: Any = conn, _name: str = spec["name"]) -> str:
            return await ctx.stack.mcp.call(_conn, _name, a)

        schema = spec["schema"] or {"type": "object"}
        out[full] = Tool(full, f"[MCP {conn.server.name}] {spec['description']}"[:1000], schema.get("properties", {}),
                         call, schema.get("required", []), writes=True)
    return out


from . import media_tools  # noqa: E402,F401  (registers the ComfyUI media tools)
