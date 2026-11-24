import clsx from "clsx";
import { CheckCircle2, CircleSlash, ExternalLink, FlaskConical, GitBranch, KanbanSquare, Play, Plus, RotateCcw, Search, Send, Square, Target, Terminal, Trash2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { act, AgentAvatar, ago, Drawer, Empty, Field, Markdown, MemberAvatar, Modal, TaskBadge } from "../components/ui";
import { api, type Goal, type Task, type TaskStatus, type Trace } from "../lib/api";
import { go } from "../lib/nav";
import { useRefresh, useStore } from "../lib/store";

const COLUMNS: { id: string; label: string; statuses: TaskStatus[]; tone: string }[] = [
  { id: "backlog", label: "Backlog", statuses: ["proposed", "pending"], tone: "text-warn" },
  { id: "progress", label: "In progress", statuses: ["researching", "active", "testing", "evaluating", "troubleshooting"], tone: "text-brand" },
  { id: "blocked", label: "Needs you", statuses: ["blocked"], tone: "text-warn" },
  { id: "done", label: "Done", statuses: ["done"], tone: "text-ok" },
  { id: "failed", label: "Failed / cancelled", statuses: ["failed", "cancelled"], tone: "text-bad" },
];

export function BoardView({ taskId, onOpenSession }: { taskId: string | null; onOpenSession: (sid: string) => void }) {
  const store = useStore();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [goals, setGoals] = useState<Goal[]>([]);
  const [creating, setCreating] = useState(false);
  useRefresh(["tasks", "goals"], () => {
    api.tasks(store.project).then(setTasks).catch(() => undefined);
    api.goals(store.project).then(setGoals).catch(() => undefined);
  });
  const goalName = (id: string) => goals.find((g) => g.id === id)?.title;
  const open = tasks.find((t) => t.id === taskId);

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view">
        <h1 className="text-[15px] font-semibold">Board</h1>
        <span className="text-[12.5px] text-faint">Research → build → test → verify + review. Tasks wait for the tasks they depend on; the Troubleshooter takes over after repeated failures.</span>
        <div className="flex-1" />
        <button className="btn-primary" disabled={!store.canWork} onClick={() => setCreating(true)}><Plus size={14} /> New task</button>
      </div>
      {tasks.length === 0 ? (
        <Empty icon={KanbanSquare} title="No tasks yet">Create one here, ask the Lead in chat to queue work, or set a goal and the Planner will fill the board.</Empty>
      ) : (
        <div className="flex min-h-0 flex-1 gap-4 overflow-x-auto p-5">
          {COLUMNS.map((c) => {
            const items = tasks.filter((t) => c.statuses.includes(t.status));
            return (
              <div key={c.id} className="flex min-w-[230px] flex-1 flex-col">
                <div className="mb-2 flex items-center gap-2 px-1 text-[12.5px] font-semibold">
                  <span className={c.tone}>●</span>{c.label}<span className="font-normal text-faint">{items.length}</span>
                </div>
                <div className="min-h-0 flex-1 space-y-2 overflow-y-auto rounded-xl bg-raised/30 p-2">
                  {items.map((t) => {
                    const a = store.agentMap[t.assignee];
                    const live = Object.values(store.live).find((r) => r.session === t.session);
                    return (
                      <button key={t.id} onClick={() => go("board", t.id)} className={clsx("card block w-full p-3 text-left transition hover:border-faint", live && "shadow-glow")}>
                        <div className="mb-1.5 flex items-center gap-1.5"><TaskBadge status={t.status} />
                          {t.attempts.length > 1 && <span className="chip border-line text-faint">try {t.attempts.length}</span>}
                          {t.verify && <Terminal size={12} className="text-faint" />}
                          {t.research && <span title={t.findings ? "researched" : "research first"}><Search size={12} className={t.findings ? "text-accent" : "text-faint"} /></span>}
                          {t.depends_on?.some((d) => tasks.find((x) => x.id === d && x.status !== "done")) && <span title="waiting for another task"><GitBranch size={12} className="text-warn" /></span>}
                          <span className="ml-auto text-[10.5px] text-faint">{ago(t.updated)}</span>
                        </div>
                        <div className="text-[13px] font-medium leading-snug">{t.title}</div>
                        {t.question && <div className="mt-1 line-clamp-2 text-[12px] text-warn">{t.question}</div>}
                        <div className="mt-2 flex items-center gap-1.5 text-[11px] text-faint">
                          {a ? <><AgentAvatar agent={a} size={16} pulse={!!live} /><span style={{ color: a.color }}>{a.name}</span></> : <span>unassigned</span>}
                          {live?.tool && <span className="truncate font-mono">· {live.tool}</span>}
                          {t.goal && <span className="ml-auto flex min-w-0 items-center gap-1 truncate"><Target size={11} />{goalName(t.goal)}</span>}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
      <NewTask open={creating} onClose={() => setCreating(false)} />
      {open && <TaskDetail task={open} all={tasks} goal={goalName(open.goal)} onClose={() => go("board")} onOpenSession={onOpenSession} />}
    </div>
  );
}

function NewTask({ open, onClose }: { open: boolean; onClose: () => void }) {
  const store = useStore();
  const [f, setF] = useState({ title: "", description: "", verify: "", research: "", assignee: "", priority: 0, proposed: false });
  const submit = async () => {
    if (await act(() => api.createTask({ project: store.project, ...f }), "Task queued")) { setF({ title: "", description: "", verify: "", research: "", assignee: "", priority: 0, proposed: false }); onClose(); }
  };
  return (
    <Modal open={open} onClose={onClose} title="New task" footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.title.trim()} onClick={submit}>{f.proposed ? "Propose" : "Queue"}</button></>}>
      <Field label="Title"><input className="input" autoFocus value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Add pagination to /api/users" /></Field>
      <Field label="Description" hint="What done looks like; context the builder needs."><textarea className="input min-h-28" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <Field label="Verify command" hint="Runs in the sandbox after each attempt. Exit 0 = success; it outranks the reviewer's verdict.">
        <input className="input font-mono text-[12.5px]" value={f.verify} onChange={(e) => setF({ ...f, verify: e.target.value })} placeholder="pytest -q tests/test_users.py" />
      </Field>
      <Field label="Research first (optional)" hint="Questions the Researcher answers before the build starts, so the builder doesn't have to dig.">
        <textarea className="input min-h-16" value={f.research} onChange={(e) => setF({ ...f, research: e.target.value })} placeholder="How does pagination work elsewhere in this API?" />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Assignee">
          <select className="input" value={f.assignee} onChange={(e) => setF({ ...f, assignee: e.target.value })}>
            <option value="">Orchestrator picks a builder</option>
            {store.agents.filter((a) => a.enabled && (a.role === "executor" || a.role === "specialist" || a.role === "researcher" || a.role === "tester")).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </Field>
        <Field label="Priority"><input className="input" type="number" value={f.priority} onChange={(e) => setF({ ...f, priority: Number(e.target.value) })} /></Field>
      </div>
      <label className="flex items-center gap-2 text-[13px] text-muted"><input type="checkbox" checked={f.proposed} onChange={(e) => setF({ ...f, proposed: e.target.checked })} /> Propose only: wait for my approval before running</label>
    </Modal>
  );
}

function TaskDetail({ task: t, all, goal, onClose, onOpenSession }: { task: Task; all: Task[]; goal?: string; onClose: () => void; onOpenSession: (sid: string) => void }) {
  const store = useStore();
  const [note, setNote] = useState("");
  const action = async (a: string, text?: string) => { await act(() => api.taskAction(t.id, a, text)); setNote(""); };
  const working = ["researching", "active", "testing", "evaluating", "troubleshooting"].includes(t.status);
  const creator = store.agentMap[t.created_by];
  return (
    <Drawer open onClose={onClose} title={<div className="flex items-center gap-2"><TaskBadge status={t.status} /><span className="truncate">{t.title}</span></div>}
      actions={t.session ? <button className="btn-outline py-1 text-[12px]" onClick={() => onOpenSession(t.session)}><ExternalLink size={13} /> Transcript</button> : undefined}>
      <div className="space-y-5">
        <div className="flex flex-wrap gap-2">
          {t.status === "proposed" && <button className="btn-primary" onClick={() => action("approve")}><Play size={14} /> Approve</button>}
          {(working || t.status === "pending") && <button className="btn-danger" onClick={() => action("stop")}><Square size={13} /> Stop</button>}
          {["failed", "cancelled", "done"].includes(t.status) && <button className="btn-outline" onClick={() => action("retry", note)}><RotateCcw size={14} /> Run again</button>}
          {t.status === "blocked" && <button className="btn-primary" onClick={() => action("resume", note)} disabled={!note.trim()}><Send size={14} /> Answer & resume</button>}
          <button className="btn-ghost ml-auto hover:text-bad" onClick={async () => { if (confirm("Delete this task?") && await act(() => api.deleteTask(t.id))) onClose(); }}><Trash2 size={14} /></button>
        </div>
        {t.question && <div className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-[13px] text-warn"><b>The team asks:</b> {t.question}</div>}
        <div className="flex gap-2">
          <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder={t.status === "blocked" ? "Your answer…" : working ? "Steer the running agent…" : "Add a note for the next attempt…"}
            onKeyDown={(e) => e.key === "Enter" && note.trim() && action(t.status === "blocked" ? "resume" : "note", note)} />
          <button className="btn-outline" disabled={!note.trim()} onClick={() => action(t.status === "blocked" ? "resume" : "note", note)}><Send size={14} /></button>
        </div>
        <div className="grid grid-cols-2 gap-3 text-[12.5px]">
          <div><div className="label">Assignee</div>
            <select className="input py-1.5" value={t.assignee} onChange={(e) => act(() => api.editTask(t.id, { assignee: e.target.value }))}>
              <option value="">auto</option>
              {store.agents.filter((a) => (a.role === "executor" || a.role === "specialist" || a.role === "researcher" || a.role === "tester")).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </div>
          <div><div className="label">Origin</div><div className="flex items-center gap-1.5 py-1.5 text-muted">
            {creator ? <AgentAvatar agent={creator} size={16} /> : t.created_by && !t.created_by.startsWith("local") && t.source === "user" ? <MemberAvatar name={store.online.find((p) => p.member === t.created_by)?.name ?? "?"} size={16} /> : null}
            {creator?.name ?? t.source}{goal && <> · goal <span className="text-ink">{goal}</span></>} · {ago(t.created)}</div></div>
        </div>
        {t.description && <div><div className="label">Description</div><Markdown>{t.description}</Markdown></div>}
        {t.depends_on?.length > 0 && <div><div className="label">Waits for</div><ul className="space-y-1 text-[13px]">{t.depends_on.map((d) => {
          const dep = all.find((x) => x.id === d);
          return <li key={d} className="flex items-center gap-2">{dep && <TaskBadge status={dep.status} />}<button className="text-brand hover:underline" onClick={() => go("board", d)}>{dep?.title ?? `${d} (deleted)`}</button></li>;
        })}</ul></div>}
        {t.research && <div><div className="label flex items-center gap-1"><Search size={11} /> Research questions</div><Markdown>{t.research}</Markdown></div>}
        {t.findings && <details open={!t.attempts.length}><summary className="label cursor-pointer">Researcher's findings</summary><div className="mt-1 max-h-80 overflow-y-auto rounded-lg border border-line bg-raised/40 p-3"><Markdown>{t.findings}</Markdown></div></details>}
        {t.test_report && <div><div className="label flex items-center gap-1"><FlaskConical size={11} /> Tester</div><pre className="whitespace-pre-wrap rounded-lg border border-line bg-bg px-3 py-2 font-mono text-[12px]">{t.test_report}</pre></div>}
        {t.verify && <div><div className="label">Verify</div><code className="block rounded-lg border border-line bg-bg px-3 py-2 font-mono text-[12px]">{t.verify}</code></div>}
        {t.notes.length > 0 && <div><div className="label">Notes</div><ul className="list-disc space-y-1 pl-5 text-[13px] text-muted">{t.notes.map((n, i) => <li key={i}>{n}</li>)}</ul></div>}
        {t.result && <div><div className="label">Result</div><Markdown>{t.result}</Markdown></div>}
        <TracePanel taskId={t.id} stamp={t.updated} />
        <div>
          <div className="label">Attempts</div>
          {t.attempts.length === 0 && <p className="text-[13px] text-faint">Not started yet.</p>}
          <ol className="space-y-3">
            {[...t.attempts].reverse().map((a) => (
              <li key={a.n} className="card p-3">
                <div className="flex items-center gap-2 text-[12.5px]">
                  <AgentAvatar agent={store.agentMap[a.agent]} size={18} />
                  <span className="font-medium">#{a.n} · {store.agentMap[a.agent]?.name ?? a.agent}</span>
                  {a.verdict === "pass" && <span className="chip border-ok/40 bg-ok/10 text-ok"><CheckCircle2 size={11} /> pass</span>}
                  {a.verdict === "fail" && <span className="chip border-bad/40 bg-bad/10 text-bad"><XCircle size={11} /> fail</span>}
                  {a.verdict === "stopped" && <span className="chip border-line text-faint"><CircleSlash size={11} /> stopped</span>}
                  {a.verify_exit !== null && <span className={clsx("chip font-mono", a.verify_exit === 0 ? "border-ok/30 text-ok" : "border-bad/30 text-bad")}>verify {a.verify_exit}</span>}
                  <span className="ml-auto text-[11px] text-faint">{ago(a.started)}</span>
                </div>
                {a.feedback && <p className="mt-2 text-[12.5px] text-muted"><b className="text-ink">{a.feedback.startsWith("Tester:") ? "Test" : "Review"}:</b> {a.feedback.replace(/^Tester: /, "")}</p>}
                {a.summary && <details className="mt-2 text-[12.5px]"><summary className="cursor-pointer text-faint">builder's report</summary><div className="mt-1"><Markdown>{a.summary}</Markdown></div></details>}
                {a.diff && <details className="mt-1 text-[12.5px]"><summary className="cursor-pointer text-faint">changed files{a.branch ? ` · ${a.branch}` : ""}</summary><pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded bg-bg p-2 font-mono text-[11.5px]">{a.diff}</pre></details>}
                {a.verify_output && <details className="mt-1 text-[12.5px]"><summary className="cursor-pointer text-faint">verify output</summary><pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded bg-bg p-2 font-mono text-[11.5px]">{a.verify_output}</pre></details>}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </Drawer>
  );
}

function TracePanel({ taskId, stamp }: { taskId: string; stamp: number }) {
  const [tr, setTr] = useState<Trace | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { if (open) api.trace(taskId).then(setTr).catch(() => undefined); }, [open, taskId, stamp]);
  const tok = tr?.usage ? tr.usage.prompt + tr.usage.completion : 0;
  return (
    <details onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="label cursor-pointer">Trace{tr?.usage ? ` · ${tok.toLocaleString()} tokens · ${tr.usage.calls} model calls` : ""}</summary>
      {open && !tr && <p className="mt-1 text-[12.5px] text-faint">Loading…</p>}
      {tr && tr.steps.length === 0 && <p className="mt-1 text-[12.5px] text-faint">Nothing recorded yet.</p>}
      <ol className="mt-1 max-h-96 space-y-1 overflow-y-auto rounded-lg border border-line bg-raised/40 p-2 font-mono text-[11.5px]">
        {tr?.steps.map((s, i) => (
          <li key={i} className={s.kind === "result" ? "pl-4 text-faint" : ""}>
            {s.kind === "say" ? <>
              <span className="text-muted">{s.agent}</span> {s.text && <span>{s.text}</span>}
              {s.tools?.map((c, j) => <div key={j} className="pl-4 text-accent">{c.name}({c.arguments})</div>)}
            </> : <><span>↳ {s.tool}: </span>{s.text.slice(0, 200)}</>}
          </li>
        ))}
      </ol>
    </details>
  );
}
