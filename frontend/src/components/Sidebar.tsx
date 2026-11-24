import clsx from "clsx";
import {
  Archive, ArchiveRestore, BarChart3, Brain, Check, ChevronsUpDown, Folder, FolderOpen, KanbanSquare, Lightbulb, MessageSquare, Moon,
  Pencil, Plus, Puzzle, Settings, Sun, Target, Trash2, Users,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Project } from "../lib/api";
import { useStore } from "../lib/store";
import { act, AgentAvatar, ago, Dot, Field, MemberAvatar, Modal } from "./ui";

import type { View } from "../lib/nav";
export type { View } from "../lib/nav";

const NAV: { id: View; label: string; icon: typeof Target; group: number }[] = [
  { id: "chat", label: "Chat", icon: MessageSquare, group: 0 },
  { id: "team", label: "Team", icon: Users, group: 0 },
  { id: "files", label: "Files", icon: FolderOpen, group: 0 },
  { id: "board", label: "Board", icon: KanbanSquare, group: 1 },
  { id: "goals", label: "Goals", icon: Target, group: 1 },
  { id: "ideas", label: "Ideas", icon: Lightbulb, group: 1 },
  { id: "memory", label: "Memory", icon: Brain, group: 2 },
  { id: "usage", label: "Usage", icon: BarChart3, group: 2 },
  { id: "extensions", label: "Extensions", icon: Puzzle, group: 2 },
  { id: "settings", label: "Settings", icon: Settings, group: 2 },
];

export function Logo({ size = 28 }: { size?: number }) {
  return <img src="/stage1-mark.png" width={size} height={size} alt="STAGE-1" className="shrink-0 object-contain" />;
}

/** The full STAGE-1 lockup (emblem + wordmark), for sign-in and empty states. */
export function LogoFull({ width = 220 }: { width?: number }) {
  return <img src="/stage1-logo.png" width={width} alt="STAGE-1" className="mx-auto h-auto shrink-0 object-contain" style={{ maxWidth: "100%" }} />;
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <div className={clsx("leading-none", className)}>
      <div className="wordmark text-[16px] font-bold tracking-[0.16em]">STAGE-1</div>
      <div className="mt-0.5 text-[9.5px] font-medium uppercase tracking-[0.22em] text-faint">by SIOPS</div>
    </div>
  );
}

/** Humans on the workspace right now, and who is in this project. */
function Presence() {
  const store = useStore();
  const here = store.online.filter((p) => p.project === store.project);
  return (
    <div className="mx-3 mt-2 flex items-center gap-2 rounded-lg border border-line/70 px-2.5 py-1.5">
      <div className="min-w-0 flex-1">
        <div className="truncate text-[12px] font-medium text-ink">{store.workspace || "Workspace"}</div>
        <div className="text-[10.5px] text-faint">
          {store.online.length} online{here.length ? ` · ${here.length} here` : ""}{store.me ? ` · you: ${store.me.role}` : ""}
        </div>
      </div>
      <span className="flex -space-x-1.5">
        {store.online.slice(0, 5).map((p) => (
          <MemberAvatar key={p.member} name={p.name} color={p.color} size={20} ring
            title={`${p.name}${p.project === store.project ? (p.session ? " · in a chat here" : " · in this project") : ""}`} />
        ))}
        {store.online.length > 5 && <span className="pl-2 text-[10.5px] text-faint">+{store.online.length - 5}</span>}
      </span>
    </div>
  );
}

export function Sidebar({ view, setView, active, onOpen, onNew, theme, toggleTheme, badges }: {
  view: View; setView: (v: View) => void; active: string | null; onOpen: (sid: string) => void; onNew: () => void;
  theme: "dark" | "light"; toggleTheme: () => void; badges: Partial<Record<View, number>>;
}) {
  const store = useStore();
  const working = Object.values(store.live).filter((r) => r.project === store.project);
  const workingAgents = [...new Set(working.map((r) => r.agent))];
  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-line bg-panel/60">
      <div className="flex h-14 items-center gap-2.5 px-4">
        <Logo size={34} />
        <Wordmark className="flex-1" />
        <span title={store.connected ? "live" : "reconnecting…"}><Dot tone={store.connected ? "ok" : "bad"} /></span>
      </div>

      <div className="px-3"><ProjectSwitcher /></div>
      <Presence />

      <div className="mt-2 px-3">
        <button onClick={onNew} disabled={!store.canWork} className="btn-outline w-full justify-start"><Plus size={15} /> New chat</button>
      </div>

      <nav className="mt-3 px-3">
        {NAV.map(({ id, label, icon: Icon, group }, i) => (
          <div key={id}>
            {i > 0 && NAV[i - 1].group !== group && <div className="my-1.5 border-t border-line/60" />}
            <button onClick={() => setView(id)}
              className={clsx("flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm transition", view === id ? "bg-raised text-ink" : "text-muted hover:bg-raised/60 hover:text-ink")}>
              <Icon size={15} className={view === id ? "text-brand" : ""} />
              <span className="flex-1 text-left">{label}</span>
              {id === "team" && workingAgents.length > 0 && (
                <span className="flex -space-x-1">
                  {workingAgents.slice(0, 4).map((a) => <AgentAvatar key={a} agent={store.agentMap[a]} size={16} pulse />)}
                </span>
              )}
              {!!badges[id] && <span className="rounded-full bg-violet/15 px-1.5 text-[10px] font-semibold text-violet">{badges[id]}</span>}
            </button>
          </div>
        ))}
      </nav>

      <div className="label mt-4 px-5">Chats in {store.current?.name ?? "project"}</div>
      <div className="flex-1 space-y-px overflow-y-auto px-3 pb-3">
        {store.sessions.filter((s) => s.kind === "chat").length === 0 && <p className="px-2.5 py-2 text-[13px] text-faint">No conversations yet.</p>}
        {store.sessions.filter((s) => s.kind === "chat").map((s) => {
          const run = store.live[s.id];
          return (
            <div key={s.id} onClick={() => onOpen(s.id)}
              className={clsx("group flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[13px] transition", view === "chat" && active === s.id ? "bg-raised text-ink" : "text-muted hover:bg-raised/60 hover:text-ink")}>
              {run ? <Dot tone="live" /> : null}
              <div className="min-w-0 flex-1">
                <div className="truncate">{s.title}</div>
                <div className="flex items-center gap-1 text-[10.5px] text-faint">
                  {store.agentMap[s.agent]?.name ?? "Lead"} · {ago(s.updated)}
                  {store.online.filter((p) => p.session === s.id && p.member !== store.me?.id).map((p) => (
                    <MemberAvatar key={p.member} name={p.name} color={p.color} size={13} title={`${p.name} is viewing`} />
                  ))}
                </div>
              </div>
              <button onClick={(e) => { e.stopPropagation(); if (confirm(`Delete "${s.title}"?`)) void store.remove(s.id); }}
                className="hidden rounded p-1 text-faint hover:bg-bad/10 hover:text-bad group-hover:block" aria-label="delete conversation">
                <Trash2 size={13} />
              </button>
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-[11px] text-faint">
        <span>{working.length ? `${working.length} agent run${working.length > 1 ? "s" : ""} live` : "team idle"}</span>
        <button onClick={toggleTheme} className="btn-ghost px-1.5 py-1" title="Toggle theme">{theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}</button>
      </div>
    </aside>
  );
}

export function ProjectMark({ project, size = 26 }: { project?: Project; size?: number }) {
  const letter = (project?.name ?? "?").slice(0, 1).toUpperCase();
  return (
    <span className="inline-flex shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-brand/25 to-accent/25 font-semibold text-ink ring-1 ring-line"
      style={{ width: size, height: size, fontSize: size * 0.45 }}>{letter}</span>
  );
}

function ProjectSwitcher() {
  const store = useStore();
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState<{ open: boolean; project?: Project }>({ open: false });
  const [showArchived, setShowArchived] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const cur = store.current;
  const visible = store.projects.filter((p) => showArchived || !p.archived);
  const archived = store.projects.filter((p) => p.archived).length;

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2.5 rounded-lg border border-line bg-bg/60 px-2.5 py-2 text-left transition hover:border-faint">
        <ProjectMark project={cur} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium">{cur?.name ?? "Loading…"}</div>
          <div className="truncate font-mono text-[10.5px] text-faint">{cur?.path.replace(/^\/home\/[^/]+/, "~") ?? ""}</div>
        </div>
        <ChevronsUpDown size={14} className="shrink-0 text-faint" />
      </button>
      {open && (
        <div className="card absolute left-0 right-0 top-full z-40 mt-1 animate-rise overflow-hidden p-1">
          <div className="label px-2 pt-1">Projects</div>
          <div className="max-h-80 overflow-y-auto">
            {visible.map((p) => (
              <div key={p.id} onClick={() => { store.setProject(p.id); setOpen(false); }}
                className={clsx("group flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[13px] hover:bg-raised", p.id === store.project && "bg-raised/70")}>
                <ProjectMark project={p} size={18} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 truncate">
                    <span className={clsx("truncate", p.archived && "text-faint")}>{p.name}</span>
                    {p.archived && <span className="chip border-line text-faint">archived</span>}
                    {!p.exists && <span className="chip border-bad/40 text-bad">missing</span>}
                  </div>
                  <div className="flex gap-2 text-[10.5px] text-faint">
                    {p.counts.goals > 0 && <span>{p.counts.goals} goal{p.counts.goals > 1 ? "s" : ""}</span>}
                    {p.counts.tasks > 0 && <span>{p.counts.tasks} task{p.counts.tasks > 1 ? "s" : ""}</span>}
                    {p.counts.ideas > 0 && <span>{p.counts.ideas} idea{p.counts.ideas > 1 ? "s" : ""}</span>}
                  </div>
                </div>
                {p.id === store.project && <Check size={14} className="text-brand" />}
                {!p.default && (
                  <button onClick={async (e) => { e.stopPropagation(); if (await act(() => api.editProject(p.id, { archived: !p.archived }), p.archived ? `Restored ${p.name}` : `Archived ${p.name}`)) await store.refreshProjects(); }}
                    className="hidden rounded p-1 text-faint hover:text-ink group-hover:block" title={p.archived ? "Restore" : "Archive: hide it and stop background work"}>
                    {p.archived ? <ArchiveRestore size={12} /> : <Archive size={12} />}
                  </button>
                )}
                <button onClick={(e) => { e.stopPropagation(); setOpen(false); setDialog({ open: true, project: p }); }} className="hidden rounded p-1 text-faint hover:text-ink group-hover:block" aria-label="edit project">
                  <Pencil size={12} />
                </button>
              </div>
            ))}
          </div>
          {archived > 0 && (
            <button onClick={() => setShowArchived((v) => !v)} className="flex w-full items-center gap-1.5 px-2 py-1.5 text-[11.5px] text-faint hover:text-muted">
              <Archive size={12} /> {showArchived ? "Hide" : "Show"} archived ({archived})
            </button>
          )}
          <button onClick={() => { setOpen(false); setDialog({ open: true }); }} className="mt-1 flex w-full items-center gap-2 rounded-md border-t border-line px-2 py-2 text-[13px] text-muted hover:bg-raised hover:text-ink">
            <Plus size={14} /> New project…
          </button>
        </div>
      )}
      <ProjectDialog open={dialog.open} project={dialog.project} onClose={() => setDialog({ open: false })} />
    </div>
  );
}

function ProjectDialog({ open, project, onClose }: { open: boolean; project?: Project; onClose: () => void }) {
  const store = useStore();
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [browse, setBrowse] = useState<{ path: string; parent: string | null; dirs: string[] } | null>(null);

  useEffect(() => {
    if (!open) return;
    setName(project?.name ?? ""); setPath(project?.path ?? ""); setDescription(project?.description ?? ""); setInstructions(project?.instructions ?? "");
    setBrowse(null);
  }, [open, project]);

  const go = (p: string) => api.browse(p).then(setBrowse).catch(() => undefined);
  const save = async () => {
    if (project) {
      if (await act(() => api.editProject(project.id, { name, description, instructions }), "Project saved")) { await store.refreshProjects(); onClose(); }
    } else {
      const p = await act(() => api.createProject({ name, path, description, instructions }), "Project created");
      if (p) { await store.refreshProjects(); store.setProject(p.id); onClose(); }
    }
  };

  return (
    <Modal open={open} onClose={onClose} title={project ? "Edit project" : "New project"}
      footer={<>
        {project && !project.default && <button className="btn-danger mr-auto" onClick={async () => { if (confirm(`Remove ${project.name} from STAGE-1? Files on disk are kept.`) && await act(() => api.deleteProject(project.id), "Project removed")) { await store.refreshProjects(); onClose(); } }}>Remove</button>}
        <button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={!project && !path.trim()} onClick={save}>{project ? "Save" : "Create"}</button>
      </>}>
      {!project && (
        <Field label="Folder" hint="Agents are confined to this folder. It is created if it does not exist.">
          <div className="flex gap-2">
            <input className="input font-mono" value={path} onChange={(e) => setPath(e.target.value)} placeholder="~/code/my-app" />
            <button className="btn-outline" onClick={() => go(path || "~")}><Folder size={14} /></button>
          </div>
          {browse && (
            <div className="mt-2 max-h-48 overflow-y-auto rounded-lg border border-line bg-bg p-1 text-[13px]">
              <div className="truncate px-2 py-1 font-mono text-[11px] text-faint">{browse.path}</div>
              {browse.parent && <div className="cursor-pointer rounded px-2 py-1 text-muted hover:bg-raised" onClick={() => go(browse.parent!)}>..</div>}
              {browse.dirs.map((d) => (
                <div key={d} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 hover:bg-raised"
                  onClick={() => { const p = `${browse.path}/${d}`; setPath(p); void go(p); }}>
                  <Folder size={13} className="text-faint" />{d}
                </div>
              ))}
            </div>
          )}
        </Field>
      )}
      <Field label="Name" hint={project ? undefined : "Leave empty to use the folder name."}><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Description"><input className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What this project is" /></Field>
      <Field label="Standing instructions" hint="Every agent working in this project receives these.">
        <textarea className="input min-h-24 font-mono text-[12.5px]" value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder="e.g. Use pnpm. Run `make test` before finishing." />
      </Field>
    </Modal>
  );
}
