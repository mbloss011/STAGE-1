import clsx from "clsx";
import { Cpu, Download, MessageSquare, Pencil, Plus, RotateCcw, Trash2, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { ActivityFeed } from "../components/Activity";
import { act, AGENT_ICONS, AgentAvatar, Field, Modal, Spinner, Toggle, useNow } from "../components/ui";
import { api, type Agent, type AgentRole, type Status, type TeamTemplate } from "../lib/api";
import { go } from "../lib/nav";
import { useStore } from "../lib/store";

const ROLE_INFO: Record<AgentRole, string> = {
  lead: "Talks with the humans; routes work, never builds or plans it",
  planner: "Turns goals and plan_work requests into ordered, verifiable tasks",
  executor: "Builds: receives tasks from the orchestrator",
  researcher: "Answers questions before and during builds",
  tester: "Validates finished work; writes and runs tests",
  evaluator: "Reviews finished tasks",
  troubleshooter: "Handles repeated failures",
  specialist: "Takes delegated briefs and assigned tasks",
};
const TOOLS = ["list_files", "read_file", "write_file", "edit_file", "grep", "bash", "todo_write", "memory_search", "memory_add",
  "canvas_list", "canvas_read", "canvas_write", "web_fetch", "list_team", "delegate", "create_task", "plan_work", "load_skill", "read_skill_file", "run_skill_script"];
const COLORS = ["#22d3ee", "#a78bfa", "#34d399", "#60a5fa", "#fbbf24", "#fb7185", "#f472b6", "#f97316", "#94a3b8"];

export function TeamView({ onOpenSession, onNewChat }: { onOpenSession: (sid: string) => void; onNewChat: (agent?: string) => Promise<void> }) {
  const store = useStore();
  const [orch, setOrch] = useState<Status["orchestrator"] | null>(null);
  const [edit, setEdit] = useState<Partial<Agent> | null>(null);
  const now = useNow(1000);
  useEffect(() => {
    const load = () => api.live().then((r) => setOrch(r.orchestrator)).catch(() => undefined);
    void load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, []);
  const runs = Object.values(store.live);
  const byAgent = (id: string) => runs.filter((r) => r.agent === id);

  return (
    <div className="flex min-w-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="h-view">
          <h1 className="text-[15px] font-semibold">Team</h1>
          <span className="text-[12.5px] text-faint">{store.agents.filter((a) => a.enabled).length} agents · {runs.length} live run{runs.length === 1 ? "" : "s"}</span>
          <div className="flex-1" />
          <TeamTools onChanged={() => void store.refreshAgents()} />
          <button className="btn-primary" onClick={() => setEdit({ name: "", role: "specialist", model: "@big", tools: ["*", "!create_task"], color: COLORS[6], icon: "bot", enabled: true, max_steps: 40, temperature: 0.3, max_concurrent: 2, description: "", system_prompt: "" })}>
            <Plus size={14} /> New agent
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-6">
          <div className="card mb-6 flex items-center gap-4 px-4 py-3">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-raised text-muted"><Cpu size={18} /></span>
            <div className="flex-1">
              <div className="text-[13.5px] font-semibold">Orchestrator <span className="ml-1 text-[11px] font-normal text-faint">deterministic state machine</span></div>
              <div className="text-[12.5px] text-muted">
                {orch ? <>{orch.state} · {orch.running_tasks?.length ?? 0} task{orch.running_tasks?.length === 1 ? "" : "s"} executing{orch.planning && " · planning a goal"}{orch.ideating && " · brainstorming ideas"}</> : "…"}
              </div>
            </div>
            <div className="hidden items-center gap-1 font-mono text-[10.5px] text-faint lg:flex">
              {["queued", "executing", "reviewing", "troubleshooting", "done"].map((s, i) => (
                <span key={s} className="flex items-center gap-1">{i > 0 && <span>→</span>}<span className="rounded border border-line px-1.5 py-0.5">{s}</span></span>
              ))}
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {store.agents.map((a) => {
              const mine = byAgent(a.id);
              return (
                <div key={a.id} className={clsx("card flex flex-col p-4 transition", !a.enabled && "opacity-50")} style={mine.length ? { borderColor: `${a.color}77`, boxShadow: `0 0 0 1px ${a.color}33, 0 0 28px -10px ${a.color}` } : undefined}>
                  <div className="flex items-start gap-3">
                    <AgentAvatar agent={a} size={38} pulse={mine.length > 0} />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="text-[15px] font-semibold" style={{ color: a.color }}>{a.name}</span>
                        <span className="chip border-line text-muted">{a.role}</span>
                        {a.builtin && <span className="text-[10.5px] text-faint">built-in</span>}
                      </div>
                      <div className="mt-0.5 font-mono text-[11px] text-faint">{a.model}</div>
                    </div>
                    <Toggle on={a.enabled} label="enabled" onChange={async (v) => { await act(() => api.editAgent(a.id, { enabled: v })); await store.refreshAgents(); }} />
                  </div>
                  <p className="mt-2.5 min-h-[36px] text-[12.5px] text-muted">{a.description || ROLE_INFO[a.role]}</p>
                  <div className="mt-3 space-y-1.5">
                    {mine.length === 0 && <div className="rounded-lg border border-dashed border-line px-3 py-2 text-[12px] text-faint">idle</div>}
                    {mine.map((r) => (
                      <button key={r.session} onClick={() => onOpenSession(r.session)} className="flex w-full items-center gap-2 rounded-lg border border-line bg-bg/50 px-3 py-2 text-left hover:border-faint">
                        <Spinner className="shrink-0" />
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[12.5px]">{r.title}</div>
                          <div className="truncate font-mono text-[10.5px] text-faint">{r.kind}{r.tool ? ` · ${r.tool}` : " · thinking"} · {Math.round(now / 1000 - r.started)}s</div>
                        </div>
                      </button>
                    ))}
                  </div>
                  <div className="mt-3 flex gap-1 border-t border-line pt-3">
                    <button className="btn-ghost py-1 text-[12px]" onClick={() => onNewChat(a.id)} disabled={!a.enabled}><MessageSquare size={13} /> Chat</button>
                    <button className="btn-ghost py-1 text-[12px]" onClick={() => setEdit(a)}><Pencil size={13} /> Configure</button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
      <aside className="hidden w-[380px] shrink-0 flex-col border-l border-line bg-panel/40 xl:flex">
        <div className="flex h-14 items-center border-b border-line px-4 text-[13px] font-semibold">Handoffs & activity</div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-2">
          <ActivityFeed events={store.activity} onOpen={(k, id) => (k === "task" ? go("board", id) : onOpenSession(id))} />
        </div>
      </aside>
      <AgentEditor agent={edit} onClose={() => setEdit(null)} />
    </div>
  );
}

function AgentEditor({ agent, onClose }: { agent: Partial<Agent> | null; onClose: () => void }) {
  const store = useStore();
  const [a, setA] = useState<Partial<Agent>>({});
  const [models, setModels] = useState<string[]>([]);
  useEffect(() => {
    if (!agent) return;
    setA(agent);
    api.models().then((m) => setModels(Object.entries(m).flatMap(([pid, v]) => v.models.map((x) => `${pid}:${x}`)))).catch(() => undefined);
  }, [agent]);
  if (!agent) return null;
  const set = <K extends keyof Agent>(k: K, v: Agent[K]) => setA((x) => ({ ...x, [k]: v }));
  const tools = a.tools ?? [];
  const wildcard = tools.includes("*");
  const has = (t: string) => (wildcard ? !tools.includes(`!${t}`) : tools.includes(t));
  const toggleTool = (t: string) => {
    if (wildcard) set("tools", has(t) ? [...tools, `!${t}`] : tools.filter((x) => x !== `!${t}`));
    else set("tools", has(t) ? tools.filter((x) => x !== t) : [...tools, t]);
  };
  const save = async () => {
    const r = a.id ? await act(() => api.editAgent(a.id!, a), "Agent saved") : await act(() => api.createAgent(a), "Agent created");
    if (r) { await store.refreshAgents(); onClose(); }
  };
  return (
    <Modal open wide onClose={onClose} title={a.id ? `Configure ${agent.name}` : "New agent"}
      footer={<>
        {a.id && !a.builtin && <button className="btn-danger mr-auto" onClick={async () => { if (confirm(`Delete ${a.name}?`) && await act(() => api.deleteAgent(a.id!), "Agent deleted")) { await store.refreshAgents(); onClose(); } }}><Trash2 size={14} /> Delete</button>}
        {a.builtin && <button className="btn-ghost mr-auto" onClick={async () => { if (await act(() => api.resetAgent(a.id!), "Reset to defaults")) { await store.refreshAgents(); onClose(); } }}><RotateCcw size={14} /> Reset to default</button>}
        <button className="btn-ghost" onClick={onClose}>Cancel</button>
        <button className="btn-primary" onClick={save} disabled={!a.name?.trim()}>Save</button>
      </>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Name"><input className="input" value={a.name ?? ""} onChange={(e) => set("name", e.target.value)} /></Field>
        <Field label="Role" hint={a.builtin ? "Built-in roles are wired into the orchestrator." : ROLE_INFO[(a.role ?? "specialist") as AgentRole]}>
          <select className="input" value={a.role} disabled={a.builtin} onChange={(e) => set("role", e.target.value as AgentRole)}>
            {(Object.keys(ROLE_INFO) as AgentRole[]).map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </Field>
      </div>
      <Field label="Description" hint="Teammates read this to decide when to delegate to this agent.">
        <input className="input" value={a.description ?? ""} onChange={(e) => set("description", e.target.value)} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Model" hint="@big / @small follow Settings → Models.">
          <input className="input font-mono text-[12.5px]" list="model-list" value={a.model ?? ""} onChange={(e) => set("model", e.target.value)} />
          <datalist id="model-list">{["@big", "@small", ...models].map((m) => <option key={m} value={m} />)}</datalist>
        </Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label="Temp"><input className="input" type="number" step="0.1" min="0" max="2" value={a.temperature ?? 0.3} onChange={(e) => set("temperature", Number(e.target.value))} /></Field>
          <Field label="Max steps"><input className="input" type="number" min="1" value={a.max_steps ?? 40} onChange={(e) => set("max_steps", Number(e.target.value))} /></Field>
          <Field label="Parallel"><input className="input" type="number" min="1" value={a.max_concurrent ?? 2} onChange={(e) => set("max_concurrent", Number(e.target.value))} /></Field>
        </div>
      </div>
      <div>
        <div className="label flex items-center gap-3">Tools
          <label className="flex items-center gap-1.5 normal-case tracking-normal text-muted"><input type="checkbox" checked={wildcard} onChange={(e) => set("tools", e.target.checked ? ["*"] : TOOLS.filter(has))} /> all tools incl. MCP</label>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {TOOLS.map((t) => (
            <button key={t} onClick={() => toggleTool(t)} className={clsx("chip font-mono", has(t) ? "border-brand/50 bg-brand/10 text-brand" : "border-line text-faint")}>{t}</button>
          ))}
        </div>
      </div>
      <Field label="Extra instructions" hint="Added to this agent's role prompt.">
        <textarea className="input min-h-28 font-mono text-[12.5px]" value={a.system_prompt ?? ""} onChange={(e) => set("system_prompt", e.target.value)} placeholder="e.g. You specialise in React + Tailwind. Always add Storybook stories." />
      </Field>
      <div className="flex flex-wrap items-center gap-4">
        <div className="flex gap-1.5">{COLORS.map((c) => <button key={c} onClick={() => set("color", c)} className={clsx("h-6 w-6 rounded-full ring-offset-2 ring-offset-panel", a.color === c && "ring-2 ring-ink")} style={{ background: c }} />)}</div>
        <div className="flex flex-wrap gap-1">
          {Object.entries(AGENT_ICONS).map(([k, Icon]) => (
            <button key={k} onClick={() => set("icon", k)} className={clsx("rounded-md p-1.5", a.icon === k ? "bg-raised text-ink" : "text-faint hover:text-muted")}><Icon size={15} /></button>
          ))}
        </div>
      </div>
    </Modal>
  );
}

function TeamTools({ onChanged }: { onChanged: () => void }) {
  const store = useStore();
  const [tpls, setTpls] = useState<TeamTemplate[]>([]);
  useEffect(() => { if (store.canAdmin) api.teamTemplates().then(setTpls).catch(() => undefined); }, [store.canAdmin, store.agents.length]);
  if (!store.canAdmin) return null;
  const exportIt = async () => {
    const blob = new Blob([JSON.stringify(await api.exportTeam(), null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = "stage1-team.json"; a.click();
  };
  const importIt = (f: File | undefined) => {
    if (!f) return;
    void f.text().then((t) => act(() => api.importTeam(JSON.parse(t)), "Team imported")).then(onChanged);
  };
  const open = tpls.filter((t) => !t.installed);
  return (
    <div className="mr-2 flex items-center gap-2">
      {open.length > 0 && (
        <select className="input w-44 py-1 text-[12.5px]" value="" onChange={(e) => e.target.value && void act(() => api.applyTemplate(e.target.value), "Team added").then(onChanged)}>
          <option value="">Add a squad…</option>
          {open.map((t) => <option key={t.id} value={t.id} title={t.description}>{t.title}</option>)}
        </select>
      )}
      <button className="btn-ghost" title="Export team" onClick={() => void exportIt()}><Download size={14} /></button>
      <label className="btn-ghost cursor-pointer" title="Import team"><Upload size={14} /><input type="file" accept="application/json" className="hidden" onChange={(e) => importIt(e.target.files?.[0])} /></label>
    </div>
  );
}
