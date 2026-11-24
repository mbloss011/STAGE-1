import clsx from "clsx";
import { Archive, ExternalLink, Pause, Play, Plus, RefreshCw, Send, Target, Trash2, X } from "lucide-react";
import { useState } from "react";
import { act, ago, Empty, Field, GoalBadge, Modal, Progress, Spinner, TaskBadge } from "../components/ui";
import { api, type Goal, type Session, type Task } from "../lib/api";
import { go } from "../lib/nav";
import { useRefresh, useStore } from "../lib/store";

export function GoalsView({ onOpenSession }: { onOpenSession: (sid: string) => void }) {
  const store = useStore();
  const [goals, setGoals] = useState<Goal[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  useRefresh(["goals", "tasks"], () => {
    api.goals(store.project).then((gs) => { setGoals(gs); setSel((s) => s ?? gs[0]?.id ?? null); }).catch(() => undefined);
    api.tasks(store.project).then(setTasks).catch(() => undefined);
  });
  const g = goals.find((x) => x.id === sel);
  return (
    <div className="flex min-w-0 flex-1">
      <div className="flex w-[340px] shrink-0 flex-col border-r border-line">
        <div className="h-view"><h1 className="flex-1 text-[15px] font-semibold">Goals</h1><button className="btn-primary py-1" onClick={() => setCreating(true)}><Plus size={14} /> New</button></div>
        <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
          {goals.length === 0 && <Empty icon={Target} title="No goals yet">A goal is a long-horizon objective. The Planner breaks it into tasks, the team executes them, and the Planner re-assesses until every success criterion is met.</Empty>}
          {goals.map((x) => (
            <button key={x.id} onClick={() => setSel(x.id)} className={clsx("card block w-full p-3 text-left transition hover:border-faint", sel === x.id && "border-brand/50")}>
              <div className="mb-1 flex items-center gap-2"><GoalBadge status={x.status} />{x.planning && <span className="chip border-violet/40 text-violet">planning <Spinner /></span>}<span className="ml-auto text-[11px] text-faint">{x.progress}%</span></div>
              <div className="text-[13.5px] font-medium">{x.title}</div>
              <Progress value={x.progress} className="mt-2" />
              {x.question && <div className="mt-2 line-clamp-2 text-[12px] text-warn">{x.question}</div>}
            </button>
          ))}
        </div>
      </div>
      <div className="min-w-0 flex-1 overflow-y-auto">
        {g ? <GoalDetail key={g.id} goal={g} tasks={tasks.filter((t) => t.goal === g.id)} onOpenSession={onOpenSession} /> : null}
      </div>
      <NewGoal open={creating} onClose={() => setCreating(false)} onCreated={(id) => setSel(id)} />
    </div>
  );
}

function GoalDetail({ goal: g, tasks, onOpenSession }: { goal: Goal; tasks: Task[]; onOpenSession: (sid: string) => void }) {
  const store = useStore();
  const [note, setNote] = useState("");
  const planner = store.agentMap.planner;
  const action = (a: string, text?: string) => act(() => api.goalAction(g.id, a, text)).then(() => setNote(""));
  const openPlanner = async () => {
    const ss: Session[] = await api.sessions(store.project);
    const s = ss.find((x) => x.kind === "goal" && x.ref === g.id);
    if (s) onOpenSession(s.id);
  };
  return (
    <div className="mx-auto max-w-3xl space-y-6 p-8">
      <div>
        <div className="mb-2 flex items-center gap-2">
          <GoalBadge status={g.status} />
          <span className="text-[12px] text-faint">created {ago(g.created)} · {g.tasks_today} task{g.tasks_today === 1 ? "" : "s"} planned today</span>
          <div className="ml-auto flex gap-1">
            {g.status === "active" ? <button className="btn-ghost py-1" onClick={() => action("pause")}><Pause size={14} /> Pause</button>
              : g.status !== "achieved" && <button className="btn-ghost py-1" onClick={() => action("resume", note)}><Play size={14} /> Resume</button>}
            <button className="btn-ghost py-1" title="Re-plan now" onClick={() => action("plan")}><RefreshCw size={14} /></button>
            <button className="btn-ghost py-1" title="Planner transcript" onClick={openPlanner}><ExternalLink size={14} /></button>
            {g.status !== "archived" && <button className="btn-ghost py-1" title="Archive" onClick={() => action("archive")}><Archive size={14} /></button>}
            <button className="btn-ghost py-1 hover:text-bad" onClick={async () => { if (confirm("Delete this goal?")) await act(() => api.deleteGoal(g.id)); }}><Trash2 size={14} /></button>
          </div>
        </div>
        <h2 className="text-xl font-semibold">{g.title}</h2>
        {g.vision && <p className="mt-2 whitespace-pre-wrap text-[14px] text-muted">{g.vision}</p>}
        <div className="mt-4 flex items-center gap-3"><Progress value={g.progress} className="flex-1" /><span className="text-[13px] font-semibold">{g.progress}%</span></div>
      </div>
      {g.question && <div className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-[13.5px] text-warn"><b>{planner?.name ?? "Planner"} asks:</b> {g.question}</div>}
      <div className="flex gap-2">
        <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder={g.status === "paused" ? "Answer or steer, then resume…" : "Add a note that steers the planner…"}
          onKeyDown={(e) => e.key === "Enter" && note.trim() && action(g.status === "paused" ? "resume" : "note", note)} />
        <button className="btn-outline" disabled={!note.trim()} onClick={() => action(g.status === "paused" ? "resume" : "note", note)}><Send size={14} /></button>
      </div>
      {g.success.length > 0 && (
        <div><div className="label">Success criteria</div>
          <ul className="space-y-1">{g.success.map((s, i) => <li key={i} className="flex gap-2 text-[13.5px]"><span className="text-brand">◆</span>{s}</li>)}</ul></div>
      )}
      <div>
        <div className="label">Tasks ({tasks.length})</div>
        {tasks.length === 0 && <p className="text-[13px] text-faint">{g.status === "active" ? "The planner will queue the first tasks shortly." : "No tasks."}</p>}
        <div className="space-y-1.5">
          {tasks.map((t) => (
            <button key={t.id} onClick={() => go("board", t.id)} className="flex w-full items-center gap-2.5 rounded-lg border border-line bg-panel px-3 py-2 text-left hover:border-faint">
              <TaskBadge status={t.status} /><span className="min-w-0 flex-1 truncate text-[13px]">{t.title}</span><span className="text-[11px] text-faint">{ago(t.updated)}</span>
            </button>
          ))}
        </div>
      </div>
      <div>
        <div className="label">Journal</div>
        <ol className="space-y-2 border-l border-line pl-4">
          {[...g.journal].reverse().map((e, i) => (
            <li key={i} className="text-[13px]">
              <span className={clsx("chip mr-2", e.kind === "question" ? "border-warn/40 text-warn" : e.kind === "achieved" ? "border-ok/40 text-ok" : e.kind === "plan" ? "border-violet/40 text-violet" : "border-line text-faint")}>{e.kind}</span>
              <span className="whitespace-pre-wrap text-muted">{e.text}</span>
              <span className="ml-2 text-[11px] text-faint">{ago(e.ts)}</span>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

function NewGoal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: string) => void }) {
  const store = useStore();
  const [title, setTitle] = useState("");
  const [vision, setVision] = useState("");
  const [success, setSuccess] = useState<string[]>([""]);
  const submit = async () => {
    const g = await act(() => api.createGoal({ project: store.project, title, vision, success: success.filter((s) => s.trim()) }), "Goal created: the planner is on it");
    if (g) { onCreated(g.id); setTitle(""); setVision(""); setSuccess([""]); onClose(); }
  };
  return (
    <Modal open={open} onClose={onClose} title="New goal" footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!title.trim()} onClick={submit}>Create goal</button></>}>
      <Field label="Goal"><input className="input" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Ship v1 of the billing API" /></Field>
      <Field label="Vision" hint="Why, for whom, constraints. The planner reads this every time it plans."><textarea className="input min-h-24" value={vision} onChange={(e) => setVision(e.target.value)} /></Field>
      <div>
        <div className="label">Success criteria</div>
        <div className="space-y-2">
          {success.map((s, i) => (
            <div key={i} className="flex gap-2">
              <input className="input" value={s} onChange={(e) => setSuccess(success.map((x, j) => (j === i ? e.target.value : x)))} placeholder="POST /v1/invoices returns 201 (tests pass)" />
              {success.length > 1 && <button className="btn-ghost px-2" onClick={() => setSuccess(success.filter((_, j) => j !== i))}><X size={14} /></button>}
            </div>
          ))}
          <button className="btn-ghost text-[12.5px]" onClick={() => setSuccess([...success, ""])}><Plus size={13} /> criterion</button>
        </div>
      </div>
    </Modal>
  );
}
