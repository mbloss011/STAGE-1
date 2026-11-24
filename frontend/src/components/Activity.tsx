import clsx from "clsx";
import { ArrowRight, CheckCircle2, Cpu, FileText, FlaskConical, Lightbulb, ListPlus, Route, Target, Terminal, User, UserPlus, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import type { ActivityEvent } from "../lib/api";
import { useStore } from "../lib/store";
import { AgentAvatar, ago, TaskBadge } from "./ui";

function Who({ id, name }: { id?: string | null; name?: string }) {
  const { agentMap, me } = useStore();
  if (!id || id === "orchestrator") return <span className="inline-flex items-center gap-1 font-medium text-muted"><Cpu size={12} />Orchestrator</span>;
  if (id === "user") return <span className="inline-flex items-center gap-1 font-medium text-muted"><User size={12} />{name && name !== me?.name ? name : "You"}</span>;
  const a = agentMap[id];
  return <span className="font-medium" style={{ color: a?.color }}>{a?.name ?? id}</span>;
}

export function ActivityItem({ ev, onOpen }: { ev: ActivityEvent; onOpen?: (kind: "session" | "task", id: string) => void }) {
  const { agentMap } = useStore();
  const d = ev.data;
  let icon: ReactNode = <AgentAvatar agent={ev.agent ? agentMap[ev.agent] : null} size={20} />;
  let body: ReactNode = <span className="text-muted">{ev.type}</span>;
  const link = (kind: "session" | "task", id: string, label: ReactNode) =>
    onOpen ? <button className="text-left hover:underline" onClick={() => onOpen(kind, id)}>{label}</button> : label;

  switch (ev.type) {
    case "agent.delegate":
      body = <><Who id={d.agent} /> <ArrowRight size={11} className="inline text-faint" /> <Who id={d.to} />: {link("session", d.sub, <span className="text-muted">{d.brief}</span>)}</>;
      break;
    case "agent.report":
      body = <><Who id={d.from} /> reported back to <Who id={d.agent} /></>;
      break;
    case "task.created":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-violet/15 text-violet"><ListPlus size={12} /></span>;
      body = <><Who id={ev.agent} name={d.by} /> queued {link("task", d.task, <span className="font-medium">{d.title}</span>)}</>;
      break;
    case "task.transition":
      body = (
        <>
          {link("task", d.task, <span className="font-medium">{d.title}</span>)} <TaskBadge status={d.to} />
          {d.to_agent && <> → <Who id={d.to_agent} /></>}
          {d.attempt > 1 && <span className="text-faint"> attempt {d.attempt}</span>}
          {d.feedback && <div className="mt-0.5 line-clamp-2 text-[12px] text-muted">{d.feedback}</div>}
          {d.question && <div className="mt-0.5 text-[12px] text-warn">{d.question}</div>}
        </>
      );
      break;
    case "task.tested":
      icon = <span className={clsx("flex h-5 w-5 items-center justify-center rounded-md", d.pass ? "bg-ok/15 text-ok" : "bg-bad/15 text-bad")}><FlaskConical size={12} /></span>;
      body = <><Who id={ev.agent} /> {d.pass ? <span className="text-ok">validated</span> : <span className="text-bad">found failures in</span>} {link("task", d.task, <span className="font-medium">the task</span>)}<div className="mt-0.5 line-clamp-2 text-[12px] text-muted">{d.report}</div></>;
      break;
    case "flow.redirect":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-warn/15 text-warn"><Route size={12} /></span>;
      body = <>Flow control redirected <Who id={ev.agent} />: <span className="text-muted">{String(d.reason ?? "").replace(/^ERROR: flow control: /, "")}</span></>;
      break;
    case "member.added":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-brand/15 text-brand"><UserPlus size={12} /></span>;
      body = <><span className="font-medium">{d.by}</span> added <span className="font-medium">{d.name}</span> as {d.role}</>;
      break;
    case "task.verify":
      icon = <span className={clsx("flex h-5 w-5 items-center justify-center rounded-md", d.exit === 0 ? "bg-ok/15 text-ok" : "bg-bad/15 text-bad")}><Terminal size={12} /></span>;
      body = <>verify {d.exit === 0 ? <span className="text-ok">passed</span> : <span className="text-bad">exited {d.exit}</span>}</>;
      break;
    case "goal.created": case "goal.planning": case "goal.planned":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-brand/15 text-brand"><Target size={12} /></span>;
      body = ev.type === "goal.planning" ? <><Who id={ev.agent} /> is planning <span className="font-medium">{d.title}</span></>
        : ev.type === "goal.created" ? <>New goal <span className="font-medium">{d.title}</span></>
        : <><Who id={ev.agent} /> planned <span className="font-medium">{d.title}</span>: {d.progress}% · {d.tasks} new task{d.tasks === 1 ? "" : "s"}{d.status !== "active" && <> · {d.status}</>}</>;
      break;
    case "canvas":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-info/15 text-info"><FileText size={12} /></span>;
      body = <><Who id={ev.agent} /> wrote <span className="font-medium">{d.title}</span> on the canvas</>;
      break;
    case "ideas.new":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-warn/15 text-warn"><Lightbulb size={12} /></span>;
      body = <><Who id={ev.agent} /> proposed {d.count} idea{d.count > 1 ? "s" : ""}</>;
      break;
    case "idea.promoted":
      icon = <span className="flex h-5 w-5 items-center justify-center rounded-md bg-ok/15 text-ok"><CheckCircle2 size={12} /></span>;
      body = <>Idea <span className="font-medium">{d.title}</span> became a {d.as}</>;
      break;
    default:
      icon = <XCircle size={14} className="text-faint" />;
  }
  return (
    <div className="flex gap-2.5 py-1.5 text-[12.5px] leading-snug">
      <div className="mt-px">{icon}</div>
      <div className="min-w-0 flex-1">{body}</div>
      <div className="shrink-0 text-[10.5px] text-faint">{ago(ev.ts)}</div>
    </div>
  );
}

export function ActivityFeed({ events, onOpen, limit = 200 }: { events: ActivityEvent[]; onOpen?: (kind: "session" | "task", id: string) => void; limit?: number }) {
  if (!events.length) return <p className="py-6 text-center text-[13px] text-faint">No activity yet.</p>;
  return <div className="divide-y divide-line/50">{events.slice(0, limit).map((e, i) => <ActivityItem key={e.id ?? i} ev={e} onOpen={onOpen} />)}</div>;
}
