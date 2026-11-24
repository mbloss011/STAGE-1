import { Plug, Plus, Sparkles, TestTube2, Trash2, Upload, Webhook } from "lucide-react";
import { useState } from "react";
import { act, Empty, Field, Modal, Tabs, Toggle } from "../components/ui";
import { api, type Hook, type McpServer, type Skill } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

const SKILL_TEMPLATE = `---
name: my-skill
description: When to use this skill (agents see only this line until they load it)
---

# My skill

Step-by-step instructions the agent follows once it loads the skill.
`;

export function ExtensionsView() {
  const [tab, setTab] = useState<"skills" | "mcp" | "hooks">("skills");
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view"><h1 className="text-[15px] font-semibold">Extensions</h1><span className="text-[12.5px] text-faint">Changes reach agents that are already running.</span></div>
      <Tabs className="px-6" value={tab} onChange={setTab} tabs={[{ id: "skills", label: <><Sparkles size={14} /> Skills</> }, { id: "mcp", label: <><Plug size={14} /> MCP servers</> }, { id: "hooks", label: <><Webhook size={14} /> Hooks</> }]} />
      <div className="min-h-0 flex-1 overflow-y-auto p-6"><div className="mx-auto max-w-4xl">
        {tab === "skills" && <SkillsTab />}
        {tab === "mcp" && <McpTab />}
        {tab === "hooks" && <HooksTab />}
      </div></div>
    </div>
  );
}

function SkillsTab() {
  const store = useStore();
  const [skills, setSkills] = useState<Skill[]>([]);
  const [edit, setEdit] = useState<{ text: string; scope: string } | null>(null);
  const load = () => api.skills(store.project).then(setSkills).catch(() => undefined);
  useRefresh(["skills"], () => { void load(); });
  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <p className="flex-1 text-[13px] text-muted">Agent Skills folders (<span className="font-mono">SKILL.md</span> + references/, scripts/, assets/). Only names and descriptions sit in prompts; agents call <span className="font-mono">load_skill</span> when a task matches.</p>
        <label className="btn-outline cursor-pointer"><Upload size={14} /> Upload .zip
          <input type="file" accept=".zip,.skill" hidden onChange={async (e) => { const f = e.target.files?.[0]; if (f) { const r = await act(() => api.uploadSkill(f, "global")); if (r) { void load(); } } e.target.value = ""; }} />
        </label>
        <button className="btn-primary" onClick={() => setEdit({ text: SKILL_TEMPLATE, scope: "global" })}><Plus size={14} /> New skill</button>
      </div>
      {skills.length === 0 ? <Empty icon={Sparkles} title="No skills installed" /> : skills.map((s) => (
        <div key={s.name} className="card flex items-start gap-3 p-4">
          <Sparkles size={16} className="mt-0.5 text-violet" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2"><span className="font-mono text-[13.5px] font-semibold">{s.name}</span><span className="chip border-line text-faint">{s.scope}</span>{s.files.length > 0 && <span className="text-[11px] text-faint">{s.files.length} files</span>}</div>
            <p className="mt-0.5 text-[13px] text-muted">{s.description}</p>
          </div>
          <button className="btn-ghost py-1 text-[12px]" onClick={async () => { const d = await api.skill(s.name, store.project); setEdit({ text: d.text, scope: s.scope }); }}>Edit</button>
          <button className="btn-ghost px-1.5 hover:text-bad" onClick={async () => { if (confirm(`Delete skill ${s.name}?`) && await act(() => api.deleteSkill(s.name, store.project))) void load(); }}><Trash2 size={14} /></button>
        </div>
      ))}
      {edit && (
        <Modal open wide onClose={() => setEdit(null)} title="SKILL.md" footer={<><button className="btn-ghost" onClick={() => setEdit(null)}>Cancel</button>
          <button className="btn-primary" onClick={async () => { if (await act(() => api.saveSkill(edit.text, edit.scope, store.project), "Skill saved")) { setEdit(null); void load(); } }}>Save</button></>}>
          <Field label="Scope"><select className="input" value={edit.scope} onChange={(e) => setEdit({ ...edit, scope: e.target.value })}><option value="global">All projects</option><option value="project">This project only</option></select></Field>
          <textarea className="input min-h-[380px] font-mono text-[12.5px]" value={edit.text} onChange={(e) => setEdit({ ...edit, text: e.target.value })} />
        </Modal>
      )}
    </div>
  );
}

function McpTab() {
  const [servers, setServers] = useState<McpServer[]>([]);
  const [adding, setAdding] = useState(false);
  const [mode, setMode] = useState<"form" | "json">("form");
  const [f, setF] = useState({ name: "", transport: "stdio", command: "", args: "", url: "" });
  const [json, setJson] = useState("");
  const load = () => api.mcp().then(setServers).catch(() => undefined);
  useRefresh(["mcp"], () => { void load(); });
  const add = async () => {
    const ok = mode === "json" ? await act(() => api.importMcp(json), "Imported")
      : await act(() => api.addMcp({ name: f.name, transport: f.transport as "stdio" | "http", command: f.command, args: f.args.trim() ? f.args.trim().split(/\s+/) : [], url: f.url }), "Server added");
    if (ok) { setAdding(false); setTimeout(load, 1500); }
  };
  return (
    <div className="space-y-4">
      <div className="flex gap-2"><p className="flex-1 text-[13px] text-muted">Model Context Protocol servers. Their tools appear to agents as <span className="font-mono">mcp__server__tool</span>.</p>
        <button className="btn-primary" onClick={() => setAdding(true)}><Plus size={14} /> Add server</button></div>
      {servers.length === 0 ? <Empty icon={Plug} title="No MCP servers" /> : servers.map((s) => (
        <div key={s.id} className="card p-4">
          <div className="flex items-center gap-3">
            <span className={s.status === "ready" ? "text-ok" : s.status === "error" ? "text-bad" : "text-faint"}>●</span>
            <span className="font-medium">{s.name}</span><span className="chip border-line text-faint">{s.transport}</span><span className="text-[12px] text-faint">{s.status}</span>
            <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-faint">{s.transport === "stdio" ? `${s.command} ${s.args.join(" ")}` : s.url}</span>
            <Toggle on={s.enabled} onChange={async (v) => { await act(() => api.editMcp(s.id, { enabled: v })); setTimeout(load, 1200); }} />
            <button className="btn-ghost px-1.5 hover:text-bad" onClick={async () => { if (confirm(`Remove ${s.name}?`) && await act(() => api.deleteMcp(s.id))) void load(); }}><Trash2 size={14} /></button>
          </div>
          {s.error && <p className="mt-2 text-[12px] text-bad">{s.error}</p>}
          {s.tools.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{s.tools.map((t) => <span key={t} className="chip border-line font-mono text-muted">{t}</span>)}</div>}
        </div>
      ))}
      <Modal open={adding} onClose={() => setAdding(false)} title="Add MCP server" footer={<><button className="btn-ghost" onClick={() => setAdding(false)}>Cancel</button><button className="btn-primary" onClick={add}>Add</button></>}>
        <Tabs value={mode} onChange={setMode} tabs={[{ id: "form", label: "Form" }, { id: "json", label: "Paste mcpServers JSON" }]} />
        {mode === "json" ? <textarea className="input min-h-48 font-mono text-[12px]" value={json} onChange={(e) => setJson(e.target.value)} placeholder={'{"mcpServers": {"fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]}}}'} /> : (
          <>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
              <Field label="Transport"><select className="input" value={f.transport} onChange={(e) => setF({ ...f, transport: e.target.value })}><option value="stdio">stdio</option><option value="http">streamable HTTP</option></select></Field>
            </div>
            {f.transport === "stdio" ? <>
              <Field label="Command"><input className="input font-mono" value={f.command} onChange={(e) => setF({ ...f, command: e.target.value })} placeholder="npx" /></Field>
              <Field label="Arguments"><input className="input font-mono" value={f.args} onChange={(e) => setF({ ...f, args: e.target.value })} placeholder="-y @modelcontextprotocol/server-github" /></Field>
            </> : <Field label="URL"><input className="input font-mono" value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://example.com/mcp" /></Field>}
          </>
        )}
      </Modal>
    </div>
  );
}

function HooksTab() {
  const [hooks, setHooks] = useState<Hook[]>([]);
  const [f, setF] = useState({ event: "pre_tool", matcher: "bash", command: "" });
  const [out, setOut] = useState<Record<string, string>>({});
  const load = () => api.hooks().then(setHooks).catch(() => undefined);
  useRefresh(["settings"], () => { void load(); });
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted">Shell commands run on events, with the event as JSON on stdin. Exit 0 adds stdout as context; exit 2 blocks the action (stderr is the reason). Same protocol as Claude Code hooks.</p>
      <div className="card flex flex-wrap gap-2 p-3">
        <select className="input w-40" value={f.event} onChange={(e) => setF({ ...f, event: e.target.value })}>{["pre_tool", "post_tool", "user_prompt", "task_done", "goal_achieved", "stop"].map((e) => <option key={e}>{e}</option>)}</select>
        {f.event.endsWith("_tool") && <input className="input w-32 font-mono" value={f.matcher} onChange={(e) => setF({ ...f, matcher: e.target.value })} placeholder="tool glob" />}
        <input className="input min-w-64 flex-1 font-mono" value={f.command} onChange={(e) => setF({ ...f, command: e.target.value })} placeholder={`jq -e '.arguments.command | test("rm -rf") | not' >/dev/null || { echo "no rm -rf" >&2; exit 2; }`} />
        <button className="btn-primary" disabled={!f.command.trim()} onClick={async () => { if (await act(() => api.addHook(f), "Hook added")) { setF({ ...f, command: "" }); void load(); } }}><Plus size={14} /></button>
      </div>
      {hooks.length === 0 ? <Empty icon={Webhook} title="No hooks" /> : hooks.map((h) => (
        <div key={h.id} className="card p-3">
          <div className="flex items-center gap-2">
            <span className="chip border-violet/40 text-violet">{h.event}</span>{h.event.endsWith("_tool") && <span className="chip border-line font-mono text-muted">{h.matcher}</span>}
            <code className="min-w-0 flex-1 truncate font-mono text-[12px]">{h.command}</code>
            <button className="btn-ghost py-1 text-[12px]" onClick={async () => { const r = await act(() => api.testHook(h.id)); if (r) setOut((o) => ({ ...o, [h.id]: `exit ${r.exit}\n${r.stdout}${r.stderr}` })); }}><TestTube2 size={13} /> Test</button>
            <Toggle on={h.enabled} onChange={async (v) => { await act(() => api.editHook(h.id, { enabled: v })); void load(); }} />
            <button className="btn-ghost px-1.5 hover:text-bad" onClick={async () => { if (await act(() => api.deleteHook(h.id))) void load(); }}><Trash2 size={14} /></button>
          </div>
          {out[h.id] && <pre className="mt-2 max-h-40 overflow-auto rounded bg-bg p-2 font-mono text-[11.5px] text-muted">{out[h.id]}</pre>}
        </div>
      ))}
    </div>
  );
}
