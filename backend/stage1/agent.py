"""The agent loop.

One ``AgentRun`` = one agent working in one session until it answers without tool calls (or hits its
step limit, is stopped, or fails). It streams everything as events, persists the transcript, accepts
steering messages between steps, runs parallel-safe tool calls concurrently (so several ``delegate``
calls fan out to teammates at once), and compacts its context when it nears the model's window.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import flow, vision
from .llm import LLMError, ToolCall, estimate_tokens
from .models import AgentProfile, Project, Session
from .observability import AGENTS_ACTIVE, TOOL_CALLS
from .team import system_prompt
from .tools import ToolCtx, toolset

if TYPE_CHECKING:
    from .core import Stack

log = logging.getLogger("stage1.agent")

TOOL_RESULT_LIMIT = 24_000
KEEP_RECENT = 8


def to_llm(rows: list[dict], image_part: Callable[[str], dict | None] | None = None, recent_images: int = 4) -> list[dict]:
    """Stored transcript rows -> OpenAI-format messages, dropping UI-only fields and error rows.

    User rows may carry ``images`` (project-relative paths). With ``image_part`` the newest ``recent_images``
    become image parts the model sees; the rest (or all, without a loader) become text placeholders.
    """
    out: list[dict] = []
    budget = recent_images if image_part else 0
    load: set[tuple[int, str]] = set()
    for i in range(len(rows) - 1, -1, -1):
        for path in reversed(rows[i].get("images") or []):
            if budget > 0:
                load.add((i, path))
                budget -= 1
    for idx, m in enumerate(rows):
        role = m.get("role")
        if role == "user":
            text = m.get("content") or ""
            if m.get("by_name"):  # shared workspaces: agents see which human is talking
                text = f"[{m['by_name']}] {text}"
            imgs = m.get("images") or []
            if not imgs:
                out.append({"role": "user", "content": text})
                continue
            parts: list[dict] = []
            notes = []
            for path in imgs:
                part = image_part(path) if image_part and (idx, path) in load else None
                if part:
                    parts.append(part)
                    notes.append(f"[image attached: {path} (shown)]")
                else:
                    notes.append(f"[image attached: {path} (not shown; use view_image or ocr to inspect it)]")
            body = "\n".join(notes) + (f"\n\n{text}" if text else "")
            out.append({"role": "user", "content": [{"type": "text", "text": body}, *parts] if parts else body})
        elif role == "assistant":
            if m.get("error") and not m.get("tool_calls") and not m.get("content"):
                continue
            msg: dict[str, Any] = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"], "arguments": c.get("arguments") or "{}"}}
                                     for c in m["tool_calls"]]
            out.append(msg)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": str(m.get("content") or "")})
        elif role == "summary":
            out.append({"role": "user", "content": f"[Summary of the earlier conversation]\n{m.get('content')}"})
            out.append({"role": "assistant", "content": "Understood. Continuing from that summary."})
    # every tool_call must be answered: repair transcripts that were cut mid-step
    answered = {m["tool_call_id"] for m in out if m["role"] == "tool"}
    fixed: list[dict] = []
    for m in out:
        fixed.append(m)
        for c in m.get("tool_calls") or []:
            if c["id"] not in answered:
                fixed.append({"role": "tool", "tool_call_id": c["id"], "content": "ERROR: interrupted before completion"})
    return fixed


def _text_of(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(p.get("text", "[image]") if p.get("type") == "text" else "[image]" for p in content)
    return str(content or "")


def _has_images(msgs: list[dict]) -> bool:
    return any(isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"]) for m in msgs)


class AgentRun:
    def __init__(self, stack: Stack, tenant: str, project: Project, session: Session, agent: AgentProfile,
                 depth: int = 0, parent_session: str = "", parent_call: str = "", extra_system: str = ""):
        self.stack = stack
        self.tenant = tenant
        self.project = project
        self.session = session
        self.agent = agent
        self.depth = depth
        self.parent_session = parent_session
        self.parent_call = parent_call
        self.extra_system = extra_system
        self.steer: asyncio.Queue[str] = asyncio.Queue()
        self.current_tool = ""
        self.started = time.time()
        self.children: list[AgentRun] = []
        self.images_ok = True  # flips off if the model rejects image input
        self.flow = flow.FlowCounters()
        self.member: dict | None = None  # the human who started this run, if any

    # ───────────────────────────────────────────── events
    async def emit(self, type_: str, data: dict, persist: bool = False) -> None:
        payload = {"session": self.session.id, "agent": self.agent.id, **data}
        if self.parent_session:
            payload["parent"] = self.parent_session
            payload["call"] = self.parent_call
        await self.stack.emit(self.tenant, self.project.id, type_, payload, agent=self.agent.id, persist=persist)

    async def _usage(self, provider: str, model: str, pin: int, pout: int) -> None:
        orch = self.stack.orchestrator
        await self.stack.db.add_usage(self.tenant, self.project.id, self.agent.id, provider, model, pin, pout,
                                      task=orch.task_sessions.get(self.session.id) if orch else None)
        if orch:
            orch.note_usage(self.session.id, pin + pout)

    async def _save(self, msg: dict) -> dict:
        msg = {**msg, "agent": self.agent.id, "ts": time.time()}
        msg["_id"] = await self.stack.db.add_message(self.tenant, self.session.id, msg)
        return msg

    # ───────────────────────────────────────────── prompt
    async def _system(self) -> str:
        roster = await self.stack.agents(self.tenant)
        team = "\n".join(f"- {a.name} ({a.role}): {a.description}" for a in roster
                         if a.enabled and a.id != self.agent.id)
        routes = flow.routes_text(self.agent, roster, (await self.stack.settings(self.tenant)).flow)
        agents_md = ""
        for name in ("AGENTS.md", "CLAUDE.md"):
            p = Path(self.project.path) / name
            if p.is_file():
                agents_md = p.read_text(errors="replace")
                break
        sp = system_prompt(self.agent, self.project.name, self.project.path, self.project.instructions,
                           self.stack.skills.prompt_index(self.project.path), team, agents_md, routes)
        lessons = await self.stack.memory.search(self.tenant, self.project.id, self.session.title, k=5,
                                                 kinds=["lesson", "preference"])
        if lessons:
            sp += "\n\nRelevant lessons and preferences from memory:\n" + "\n".join(f"- {m.text}" for m, _ in lessons)
        if self.extra_system:
            sp += "\n\n" + self.extra_system
        sp += f"\n\nCurrent time: {time.strftime('%Y-%m-%d %H:%M %Z')}"
        return sp

    def _image_part(self, rel: str) -> dict | None:
        root = Path(self.project.path).resolve()
        p = (root / rel).resolve()
        if not str(p).startswith(str(root) + "/") or not p.is_file() or not vision.is_image(p):
            return None
        try:
            return vision.image_part(p, self._max_px)
        except Exception:  # noqa: BLE001 - unreadable image: fall back to the placeholder
            log.warning("could not encode image %s", rel, exc_info=True)
            return None

    async def _history(self) -> list[dict]:
        rows = await self.stack.db.messages(self.tenant, self.session.id)
        # start from the latest summary row, if any
        for i in range(len(rows) - 1, -1, -1):
            if rows[i].get("role") == "summary":
                rows = rows[i:]
                break
        settings = await self.stack.settings(self.tenant)
        self._max_px = settings.vision.max_image_px
        native = settings.vision.native_images and self.images_ok
        return to_llm(rows, self._image_part if native else None, settings.vision.recent_images)

    async def _compact(self, msgs: list[dict], window: int) -> list[dict]:
        budget = int(window * 0.7)
        if estimate_tokens(msgs) < budget:
            return msgs
        # stage 1: shrink old tool outputs
        cut = max(1, len(msgs) - KEEP_RECENT)
        for m in msgs[1:cut]:
            if m["role"] == "tool" and len(m["content"]) > 600:
                m["content"] = m["content"][:400] + f"\n… [{len(m['content']) - 400} chars trimmed to save context]"
        if estimate_tokens(msgs) < budget:
            return msgs
        # stage 2: fold the oldest turns into a summary, cutting at a user-message boundary
        boundary = next((i for i in range(len(msgs) // 2, len(msgs)) if msgs[i]["role"] == "user"), None)
        if boundary is None or boundary <= 1:
            return msgs
        old = msgs[1:boundary]
        transcript = "\n".join(f"{m['role']}: {_text_of(m.get('content'))[:1500]}"
                               + (f" [called {', '.join(c['function']['name'] for c in m['tool_calls'])}]"
                                  if m.get("tool_calls") else "") for m in old)
        settings = await self.stack.settings(self.tenant)
        try:
            res = await self.stack.llm.complete(settings, "@small", [
                {"role": "system", "content": "Summarize this agent transcript for the agent itself: goals, decisions, "
                                              "files touched, results, open problems. Be dense; max 300 words."},
                {"role": "user", "content": transcript[-30000:]}], on_usage=self._usage)
            summary = res.text
        except Exception:  # noqa: BLE001 - deterministic fallback when the small model is down
            summary = "\n".join(f"- {m['role']}: {_text_of(m.get('content'))[:200]}" for m in old if m.get("content"))[-4000:]
        await self._save({"role": "summary", "content": summary})
        await self.emit("run.compacted", {"tokens_before": estimate_tokens(msgs)})
        return [msgs[0], {"role": "user", "content": f"[Summary of the earlier conversation]\n{summary}"},
                {"role": "assistant", "content": "Understood. Continuing from that summary."}] + msgs[boundary:]

    # ───────────────────────────────────────────── tools
    async def _call_tool(self, tools: dict, call: ToolCall) -> str:
        t = tools.get(call.name)
        if not t:
            TOOL_CALLS.labels(call.name[:60], "unknown").inc()
            return f"ERROR: unknown tool {call.name!r}. Available: {', '.join(sorted(tools))}"
        args = call.args()
        if call.arguments and not args and call.arguments.strip() not in ("{}", ""):
            return "ERROR: tool arguments were not valid JSON; retry with a JSON object"
        missing = [r for r in t.required if r not in args]
        if missing:
            return f"ERROR: missing required argument(s): {', '.join(missing)}"
        hook = await self.stack.hooks.run(self.tenant, "pre_tool", {"tool": call.name, "arguments": args,
                                                                     "agent": self.agent.id}, self.project.path, call.name)
        if hook.blocked:
            TOOL_CALLS.labels(call.name[:60], "blocked").inc()
            return f"ERROR: blocked by hook: {hook.reason}"
        fs = (await self.stack.settings(self.tenant)).flow
        refusal = flow.before_tool(self.agent, fs, self.flow, call.name)
        if refusal:
            TOOL_CALLS.labels(call.name[:60], "flow").inc()
            await self.emit("flow.redirect", {"tool": call.name, "reason": refusal[:300]}, persist=True)
            return refusal
        gate = await self.stack.approvals.gate(self.tenant, self.project.id, self.session.id, self.agent.id, call.name, args)
        if not gate.allowed:
            TOOL_CALLS.labels(call.name[:60], "denied").inc()
            return f"ERROR: this call needs human approval and was not approved: {gate.reason}. Do not retry it; choose a safer approach or ask the user."
        ctx = ToolCtx(self.stack, self.tenant, self.project, self.session, self.agent, self, call.id)
        self.current_tool = call.name
        try:
            result = await t.handler(ctx, args)
            TOOL_CALLS.labels(call.name[:60], "error" if result.startswith("ERROR") else "ok").inc()
        except asyncio.CancelledError:
            raise
        except PermissionError as e:
            result = f"ERROR: {e}"
            TOOL_CALLS.labels(call.name[:60], "denied").inc()
        except Exception as e:  # noqa: BLE001 - tool failures go back to the model, not up the stack
            log.exception("tool %s failed", call.name)
            result = f"ERROR: {e.__class__.__name__}: {e}"
            TOOL_CALLS.labels(call.name[:60], "error").inc()
        finally:
            self.current_tool = ""
        result = flow.after_tool(self.agent, fs, self.flow, call.name, result)
        post = await self.stack.hooks.run(self.tenant, "post_tool", {"tool": call.name, "arguments": args,
                                                                      "result": result[:4000]}, self.project.path, call.name)
        if post.context:
            result += f"\n[hook] {post.context.strip()}"
        if len(result) > TOOL_RESULT_LIMIT:
            result = result[:TOOL_RESULT_LIMIT] + f"\n… [{len(result) - TOOL_RESULT_LIMIT} chars truncated]"
        return result

    async def delegate(self, target: AgentProfile, brief: str, call_id: str, wrap: bool = True) -> Any:
        """Run a teammate on a brief. Returns its report, or ``(report, transcript id)`` with ``wrap=False``."""
        sub = Session(project=self.project.id, title=f"{self.agent.name} → {target.name}: {brief[:60]}", kind="sub",
                      agent=target.id, parent=self.session.id)
        await self.stack.save_session(self.tenant, sub)
        await self.emit("agent.delegate", {"to": target.id, "sub": sub.id, "brief": brief[:500], "call_id": call_id},
                        persist=True)
        child = AgentRun(self.stack, self.tenant, self.project, sub, target, self.depth + 1, self.session.id, call_id)
        self.children.append(child)
        try:
            result = await self.stack.runs.track(child, child.run(brief, from_agent=self.agent.id))
        finally:
            self.children.remove(child)
        await self.emit("agent.report", {"from": target.id, "sub": sub.id, "summary": result[:500]}, persist=True)
        if not wrap:
            return result, sub.id
        return f"[{target.name} reports — transcript {sub.id}]\n{result or '(no report)'}"

    # ───────────────────────────────────────────── main loop
    async def run(self, prompt: str | None, from_agent: str = "user", images: list[str] | None = None,
                  member: dict | None = None) -> str:
        settings = await self.stack.settings(self.tenant)
        from .media_tools import MEDIA_TOOLS
        self.member = member or self.member
        disabled = set() if settings.comfy.enabled else set(MEDIA_TOOLS)
        disabled |= flow.denied(self.agent, settings.flow)
        force = {"delegate"} if settings.flow.strict and settings.flow.routes.get(self.agent.role) else set()
        tools = toolset(self.stack, self.tenant, self.agent, disabled, force - disabled)
        schemas = [t.schema() for t in tools.values()] or None
        if prompt is not None:
            row: dict[str, Any] = {"role": "user", "content": prompt, "from": from_agent}
            if member and from_agent == "user":
                row["by"], row["by_name"] = member.get("id", ""), member.get("name", "")
            if images:
                row["images"] = images
            await self._save(row)
        AGENTS_ACTIVE.labels(self.agent.id).inc()
        await self.emit("run.start", {"title": self.session.title, "kind": self.session.kind, "depth": self.depth})
        final = ""
        status = "done"
        try:
            for step in range(self.agent.max_steps):
                msgs = [{"role": "system", "content": await self._system()}] + await self._history()
                msgs = await self._compact(msgs, settings.models.context_window)
                text, reasoning, calls = [], [], []
                try:
                    async for d in self.stack.llm.stream(settings, self.agent.model, msgs, schemas,
                                                         self.agent.temperature, on_usage=self._usage):
                        if d.reasoning:
                            reasoning.append(d.reasoning)
                            await self.emit("run.reasoning", {"text": d.reasoning})
                        if d.text:
                            text.append(d.text)
                            await self.emit("run.delta", {"text": d.text})
                        calls.extend(d.tool_calls)
                except asyncio.CancelledError:
                    if text or reasoning:
                        await self._save({"role": "assistant", "content": "".join(text), "reasoning": "".join(reasoning),
                                          "interrupted": True})
                    raise
                except LLMError as e:
                    if self.images_ok and not text and _has_images(msgs):
                        # the model probably can't take images: describe them in text and retry this step
                        self.images_ok = False
                        log.info("model %s rejected image input (%s); retrying without images", self.agent.model, e)
                        await self.emit("run.notice", {"text": "This model did not accept images; continuing with text "
                                                               "placeholders (agents can still use view_image / ocr)."})
                        continue
                    await self._save({"role": "assistant", "content": "", "error": str(e)})
                    await self.emit("run.error", {"error": str(e)})
                    status = "error"
                    return f"ERROR: {e}"
                content = "".join(text).strip()
                saved = await self._save({
                    "role": "assistant", "content": content, "reasoning": "".join(reasoning),
                    "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in calls] or None})
                await self.emit("run.message", {"message": saved})
                if content:
                    final = content
                if not calls:
                    if self.steer.empty():
                        break
                else:
                    for c in calls:
                        await self.emit("tool.start", {"id": c.id, "name": c.name, "arguments": c.arguments})
                    tool_map = {c.id: c for c in calls}
                    results: dict[str, str] = {}

                    async def go(c: ToolCall) -> None:
                        try:
                            results[c.id] = await self._call_tool(tools, c)
                        except asyncio.CancelledError:
                            results[c.id] = "ERROR: interrupted by the user"
                            raise
                        finally:
                            if c.id in results:
                                saved_t = await self._save({"role": "tool", "tool_call_id": c.id, "name": c.name,
                                                            "content": results[c.id]})
                                await self.emit("tool.end", {"id": c.id, "name": c.name, "result": results[c.id],
                                                             "message": saved_t})

                    parallel = all(tools.get(c.name) and tools[c.name].parallel_safe for c in calls)
                    try:
                        if parallel and len(calls) > 1:
                            await asyncio.gather(*(go(c) for c in calls))
                        else:
                            for c in calls:
                                await go(c)
                    except asyncio.CancelledError:
                        for cid, c in tool_map.items():
                            if cid not in results:
                                await self._save({"role": "tool", "tool_call_id": cid, "name": c.name,
                                                  "content": "ERROR: interrupted by the user"})
                        raise
                # steering: messages the user sent while we worked
                while not self.steer.empty():
                    note = self.steer.get_nowait()
                    by: dict = {}
                    if isinstance(note, tuple):  # (text, member) from a shared workspace
                        note, m = note
                        if m:
                            by = {"by": m.get("id", ""), "by_name": m.get("name", "")}
                    await self._save({"role": "user", "content": note, "from": "user", "steer": True, **by})
                    await self.emit("run.steered", {"text": note, **by})
            else:
                status = "step_limit"
                final = final or f"(stopped after {self.agent.max_steps} steps without a final answer)"
                await self.emit("run.error", {"error": f"step limit ({self.agent.max_steps}) reached"})
            return final
        except asyncio.CancelledError:
            status = "stopped"
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("agent run failed")
            status = "error"
            await self._save({"role": "assistant", "content": "", "error": f"{e.__class__.__name__}: {e}"})
            await self.emit("run.error", {"error": str(e)})
            return f"ERROR: {e}"
        finally:
            AGENTS_ACTIVE.labels(self.agent.id).dec()
            await self.stack.touch_session(self.tenant, self.session.id)
            await self.emit("run.end", {"status": status, "final": final[:2000]})
