import { ArrowRight, Copy, KeyRound, Plus, RefreshCw, Save, Trash2, UserPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { act, AgentAvatar, ago, Dot, Field, MemberAvatar, Tabs, toast, Toggle } from "../components/ui";
import { api, type AuditEntry, type AgentRole, type ApiKey, type Flow, type Member, type MemberRole, type Provider, type Settings, type Status } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

export function SettingsView({ status, refreshStatus }: { status: Status | null; refreshStatus: () => void }) {
  const [tab, setTab] = useState<"members" | "flow" | "models" | "providers" | "orchestrator" | "limits" | "approvals" | "sandbox" | "vision" | "media" | "access" | "system">("members");
  const [s, setS] = useState<Settings | null>(null);
  const [models, setModels] = useState<Record<string, { ok: boolean; models: string[]; error?: string }>>({});
  const load = () => api.settings().then(setS);
  const scan = (refresh = false) => api.models(refresh).then(setModels).catch(() => undefined);
  useEffect(() => { void load(); void scan(); }, []);
  if (!s) return null;
  const save = async (patch: Record<string, unknown>) => { if (await act(() => api.patchSettings(patch), "Settings applied")) { await load(); refreshStatus(); } };
  const all = Object.entries(models).flatMap(([pid, v]) => v.models.map((m) => `${pid}:${m}`));

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view"><h1 className="text-[15px] font-semibold">Settings</h1><span className="text-[12.5px] text-faint">Applied immediately; kept across restarts. Only owners and admins can change them.</span></div>
      <Tabs className="px-6" value={tab} onChange={setTab} tabs={[{ id: "members", label: "Members" }, { id: "flow", label: "Flow" }, { id: "models", label: "Models" }, { id: "providers", label: "Providers" }, { id: "orchestrator", label: "Orchestrator" }, { id: "limits", label: "Limits" }, { id: "approvals", label: "Approvals" }, { id: "sandbox", label: "Sandbox" }, { id: "vision", label: "Vision" }, { id: "media", label: "Media" }, { id: "access", label: "Access" }, { id: "system", label: "System" }]} />
      <div className="min-h-0 flex-1 overflow-y-auto p-6"><div className="mx-auto max-w-3xl space-y-5">
        {tab === "members" && <MembersTab s={s} onSave={save} />}
        {tab === "flow" && <FlowTab s={s} onSave={save} />}
        {tab === "models" && <ModelsTab s={s} all={all} onSave={save} onScan={() => scan(true)} />}
        {tab === "providers" && <ProvidersTab s={s} models={models} onSave={save} />}
        {tab === "orchestrator" && <OrchestratorTab s={s} onSave={save} />}
        {tab === "approvals" && <ApprovalsTab s={s} onSave={save} />}
        {tab === "limits" && <LimitsTab s={s} onSave={save} />}
        {tab === "sandbox" && <SandboxTab s={s} onSave={save} status={status} />}
        {tab === "vision" && <VisionTab s={s} onSave={save} status={status} />}
        {tab === "media" && <MediaTab s={s} onSave={save} status={status} />}
        {tab === "access" && <AccessTab />}
        {tab === "system" && <SystemTab status={status} />}
      </div></div>
    </div>
  );
}

function ModelsTab({ s, all, onSave, onScan }: { s: Settings; all: string[]; onSave: (p: Record<string, unknown>) => void; onScan: () => void }) {
  const [m, setM] = useState(s.models);
  const pick = (k: "big" | "small" | "embed" | "vision" | "ocr" | "escalate", label: string, hint: string) => (
    <Field label={label} hint={hint}>
      <input className="input font-mono text-[12.5px]" list="all-models" value={m[k]} onChange={(e) => setM({ ...m, [k]: e.target.value })} />
      {m[k] && !all.includes(m[k]) && all.length > 0 && <span className="mt-1 block text-[12px] text-warn">Not listed by any enabled provider.</span>}
    </Field>
  );
  return (
    <div className="card space-y-4 p-5">
      <div className="flex items-center"><p className="flex-1 text-[13px] text-muted">Agents use <span className="font-mono">@big</span> or <span className="font-mono">@small</span> unless configured with a specific <span className="font-mono">provider:model</span>.</p>
        <button className="btn-ghost" onClick={onScan}><RefreshCw size={14} /> Rescan</button></div>
      <datalist id="all-models">{all.map((x) => <option key={x} value={x} />)}</datalist>
      {pick("big", "Big model", "Planning, coding, tool use, reviews.")}
      {pick("small", "Small model", "Context compaction and chat titles.")}
      {pick("embed", "Embedding model", "Semantic memory. Falls back to keyword search when unavailable.")}
      {pick("vision", "Vision model", "Used by view_image to look at images, screenshots and PDF pages. Empty = the big model (it must accept images).")}
      {pick("ocr", "OCR model", "Used when the OCR engine is \"model\", e.g. a document model such as granite-docling. Empty = the vision model.")}
      {pick("escalate", "Escalation model", "A stronger model that takes over a task after it fails a few times (Orchestrator → Escalate after). Empty = never switch.")}
      <Field label="Context window (tokens)" hint="Compaction starts at 70% of this."><input className="input w-48" type="number" value={m.context_window} onChange={(e) => setM({ ...m, context_window: Number(e.target.value) })} /></Field>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ models: m })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function ProvidersTab({ s, models, onSave }: { s: Settings; models: Record<string, { ok: boolean; models: string[]; error?: string }>; onSave: (p: Record<string, unknown>) => void }) {
  const [ps, setPs] = useState<Provider[]>(s.providers);
  const set = (i: number, p: Partial<Provider>) => setPs(ps.map((x, j) => (j === i ? { ...x, ...p } : x)));
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted">Any OpenAI-compatible server (LM Studio, Ollama, vLLM, llama.cpp, OpenRouter, DeepSeek, NVIDIA NIM, Gemini) or Anthropic's native API. Keys can reference environment variables as <span className="font-mono">$NAME</span>.</p>
      {ps.map((p, i) => {
        const st = models[p.id];
        return (
          <div key={i} className="card space-y-3 p-4">
            <div className="flex items-center gap-3">
              {p.enabled && st ? <Dot tone={st.ok ? "ok" : "bad"} /> : <Dot tone="idle" />}
              <input className="input w-44 py-1 font-medium" value={p.name} onChange={(e) => set(i, { name: e.target.value })} />
              <span className="font-mono text-[11.5px] text-faint">{p.id}</span>
              <select className="input w-32 py-1" value={p.kind} onChange={(e) => set(i, { kind: e.target.value as Provider["kind"] })}><option value="openai">OpenAI API</option><option value="anthropic">Anthropic</option></select>
              <span className="flex-1 text-right text-[12px] text-faint">{p.enabled && st ? (st.ok ? `${st.models.length} models` : st.error?.slice(0, 60)) : ""}</span>
              <Toggle on={p.enabled} onChange={(v) => set(i, { enabled: v })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <input className="input font-mono text-[12px]" value={p.base_url} onChange={(e) => set(i, { base_url: e.target.value })} placeholder="base URL" />
              <input className="input font-mono text-[12px]" value={p.api_key ?? ""} onChange={(e) => set(i, { api_key: e.target.value || null })} placeholder="API key or $ENV_VAR" />
            </div>
          </div>
        );
      })}
      <div className="flex justify-between">
        <button className="btn-outline" onClick={() => { const id = prompt("Provider id (lowercase, used in model refs):"); if (id) setPs([...ps, { id, name: id, kind: "openai", base_url: "http://127.0.0.1:8000/v1", api_key: null, enabled: true }]); }}><Plus size={14} /> Add provider</button>
        <button className="btn-primary" onClick={() => onSave({ providers: ps })}><Save size={14} /> Apply</button>
      </div>
    </div>
  );
}

function Num({ label, hint, value, onChange, step }: { label: string; hint?: string; value: number; onChange: (n: number) => void; step?: number }) {
  return <Field label={label} hint={hint}><input className="input" type="number" step={step ?? 1} value={value} onChange={(e) => onChange(Number(e.target.value))} /></Field>;
}

function OrchestratorTab({ s, onSave }: { s: Settings; onSave: (p: Record<string, unknown>) => void }) {
  const [o, setO] = useState(s.orchestrator);
  return (
    <div className="card space-y-4 p-5">
      <div className="flex items-center justify-between"><div><div className="font-medium">Background orchestration</div><div className="text-[12.5px] text-muted">Runs queued tasks, plans goals and fills the ideas inbox.</div></div><Toggle on={o.enabled} onChange={(v) => setO({ ...o, enabled: v })} /></div>
      <div className="grid grid-cols-2 gap-4">
        <Num label="Parallel tasks" hint="Tasks executing at once (per tenant)." value={o.max_parallel_tasks} onChange={(n) => setO({ ...o, max_parallel_tasks: n })} />
        <Num label="Builder attempts per task" hint="Each troubleshooter round adds one." value={o.max_attempts} onChange={(n) => setO({ ...o, max_attempts: n })} />
        <Num label="Troubleshoot after (failures in a row)" hint="The Troubleshooter takes over instead of the Builder retrying blind." value={o.troubleshoot_after} onChange={(n) => setO({ ...o, troubleshoot_after: n })} />
        <Num label="Troubleshooter rounds" hint="Each round grants one more attempt." value={o.troubleshoot_rounds} onChange={(n) => setO({ ...o, troubleshoot_rounds: n })} />
        <Num label="Goal task budget / day" hint="Caps model spend per goal." value={o.goal_daily_tasks} onChange={(n) => setO({ ...o, goal_daily_tasks: n })} />
        <Num label="Ideas every (hours)" hint="0 disables the heartbeat." step={0.5} value={o.idea_interval_hours} onChange={(n) => setO({ ...o, idea_interval_hours: n })} />
        <Num label="Verify timeout (s)" value={o.verify_timeout} onChange={(n) => setO({ ...o, verify_timeout: n })} />
        <Num label="Escalate after (failed attempts)" hint="0 = never. Needs an escalation model in Models." value={o.escalate_after} onChange={(n) => setO({ ...o, escalate_after: n })} />
        <Field label="When a task passes" hint="pr pushes the task branch and opens a pull request with the GitHub CLI (gh); the remote must be set up."><select className="input" value={o.merge_mode} onChange={(e) => setO({ ...o, merge_mode: e.target.value })}><option value="merge">merge into the project folder</option><option value="pr">open a pull request</option></select></Field>
        <label className="col-span-2 flex items-center gap-2 text-[13px]"><Toggle on={o.git_isolation} onChange={(v) => setO({ ...o, git_isolation: v })} /> Git isolation: each task works on its own branch and worktree, merged on pass (git projects only)</label>
      </div>
      <label className="flex items-center gap-2 text-[13px]"><Toggle on={o.auto_approve_ideas} onChange={(v) => setO({ ...o, auto_approve_ideas: v })} /> Auto-queue task-sized ideas (no approval)</label>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ orchestrator: o })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function VisionTab({ s, onSave, status }: { s: Settings; onSave: (p: Record<string, unknown>) => void; status: Status | null }) {
  const [x, setX] = useState(s.vision);
  const o = status?.ocr;
  return (
    <div className="card space-y-4 p-5">
      <p className="text-[13px] text-muted">How agents see images. Images attached in chat go straight to the agent's model; any agent can also call <span className="font-mono">view_image</span> (ask the vision model a question) and <span className="font-mono">ocr</span> (extract text from images and scanned PDFs). <span className="font-mono">read_file</span> OCRs images and scanned PDF pages automatically.</p>
      <div className="flex flex-wrap gap-2 text-[12px]">
        <span className={o?.tesseract ? "chip text-ok" : "chip text-warn"}>tesseract {o?.tesseract ? `✓ (${o.langs.join(", ") || "no languages"})` : "not installed"}</span>
        <span className={o?.pdftoppm ? "chip text-ok" : "chip text-warn"}>pdftoppm {o?.pdftoppm ? "✓" : "not installed (needed for scanned PDFs)"}</span>
        <span className="chip">vision model: <span className="ml-1 font-mono">{s.models.vision || `${s.models.big} (big)`}</span></span>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Field label="OCR engine" hint="auto = tesseract when installed, otherwise the OCR model.">
          <select className="input" value={x.ocr_engine} onChange={(e) => setX({ ...x, ocr_engine: e.target.value })}>{["auto", "tesseract", "model", "off"].map((m) => <option key={m}>{m}</option>)}</select>
        </Field>
        <Field label="OCR languages" hint="tesseract codes joined with +, e.g. eng+deu."><input className="input font-mono" value={x.ocr_lang} onChange={(e) => setX({ ...x, ocr_lang: e.target.value })} /></Field>
        <Num label="Max image size (px, long side)" value={x.max_image_px} onChange={(n) => setX({ ...x, max_image_px: n })} />
        <Num label="Images kept in context" value={x.recent_images} onChange={(n) => setX({ ...x, recent_images: n })} />
      </div>
      <label className="flex items-center gap-2 text-[13px]"><Toggle on={x.native_images} onChange={(v) => setX({ ...x, native_images: v })} /> Send chat images directly to the agent's model (turn off for text-only models)</label>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ vision: x })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function MediaTab({ s, onSave, status }: { s: Settings; onSave: (p: Record<string, unknown>) => void; status: Status | null }) {
  const [x, setX] = useState(s.comfy);
  const c = status?.comfy;
  return (
    <div className="card space-y-4 p-5">
      <p className="text-[13px] text-muted">Your local ComfyUI and its studio nodes give agents <span className="font-mono">generate_image</span>, <span className="font-mono">character_sheet</span>, <span className="font-mono">character_variations</span>, <span className="font-mono">scene_still</span>, <span className="font-mono">generate_video</span> (keyframes / animate), <span className="font-mono">voice</span> (clone / speak), <span className="font-mono">generate_music</span> and <span className="font-mono">comfy_studio</span>. Results are saved in the project.</p>
      <div className="flex flex-wrap gap-2 text-[12px]">
        {c?.ok ? <span className="chip text-ok">ComfyUI {c.version} ✓</span> : <span className="chip text-warn">ComfyUI not reachable{c?.error ? `: ${c.error}` : ""}</span>}
        {c?.devices?.map((d) => <span key={d} className="chip">{d}</span>)}
        {c?.studios && Object.entries(c.studios).map(([k, v]) => <span key={k} className={v ? "chip text-ok" : "chip text-faint"}>{k} studio {v ? "✓" : "–"}</span>)}
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Field label="ComfyUI URL"><input className="input font-mono" value={x.url} onChange={(e) => setX({ ...x, url: e.target.value })} /></Field>
        <Field label="Output folder (in the project)"><input className="input font-mono" value={x.output_dir} onChange={(e) => setX({ ...x, output_dir: e.target.value })} /></Field>
        <Num label="Job timeout (s)" value={x.timeout} onChange={(n) => setX({ ...x, timeout: n })} />
      </div>
      <label className="flex items-center gap-2 text-[13px]"><Toggle on={x.enabled} onChange={(v) => setX({ ...x, enabled: v })} /> Offer the media tools to agents</label>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ comfy: x })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function ApprovalsTab({ s, onSave }: { s: Settings; onSave: (p: Record<string, unknown>) => void }) {
  const [x, setX] = useState(s.approvals);
  const setRule = (i: number, patch: Partial<Settings["approvals"]["rules"][number]>) => setX({ ...x, rules: x.rules.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  return (
    <div className="card space-y-4 p-5">
      <p className="text-[13px] text-muted">Rules are checked top to bottom against the tool name and its arguments (a regular expression). The first match decides: <b>ask</b> pauses the agent until someone approves or denies it, <b>deny</b> refuses, <b>allow</b> runs. No match runs the call.</p>
      <label className="flex items-center gap-2 text-[13px]"><Toggle on={x.enabled} onChange={(v) => setX({ ...x, enabled: v })} /> Approval gates on</label>
      <Num label="Seconds to wait for a human" hint="After this the call is denied and the agent is told." value={x.timeout} onChange={(n) => setX({ ...x, timeout: n })} />
      <div className="space-y-2">
        {x.rules.map((r, i) => (
          <div key={i} className="grid grid-cols-[110px_1fr_90px_32px] items-start gap-2">
            <input className="input font-mono text-[12px]" value={r.tool} onChange={(e) => setRule(i, { tool: e.target.value })} placeholder="tool or *" />
            <input className="input font-mono text-[12px]" value={r.match} onChange={(e) => setRule(i, { match: e.target.value })} placeholder="regex on the arguments (empty = always)" />
            <select className="input" value={r.action} onChange={(e) => setRule(i, { action: e.target.value as "allow" | "ask" | "deny" })}>{["ask", "deny", "allow"].map((a) => <option key={a}>{a}</option>)}</select>
            <button className="btn-ghost px-2" onClick={() => setX({ ...x, rules: x.rules.filter((_, j) => j !== i) })}>×</button>
          </div>
        ))}
        <button className="btn-ghost" onClick={() => setX({ ...x, rules: [...x.rules, { tool: "bash", match: "", action: "ask", note: "" }] })}>Add rule</button>
      </div>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ approvals: x })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function LimitsTab({ s, onSave }: { s: Settings; onSave: (p: Record<string, unknown>) => void }) {
  const [x, setX] = useState(s.limits);
  return (
    <div className="card space-y-4 p-5">
      <p className="text-[13px] text-muted">Guard rails for autonomous work. <span className="font-mono">0</span> means unlimited. Chats you start yourself are never cut off. A task that hits a limit is blocked with a question so you can raise the limit and re-run it.</p>
      <div className="grid grid-cols-3 gap-4">
        <Num label="Tokens per day" hint="Whole workspace. New tasks, goal planning and ideas pause above it." value={x.daily_tokens} onChange={(n) => setX({ ...x, daily_tokens: n })} />
        <Num label="Tokens per task" hint="All attempts and helpers." value={x.task_tokens} onChange={(n) => setX({ ...x, task_tokens: n })} />
        <Num label="Minutes per task" hint="Wall-clock, whole attempt cycle." value={x.task_minutes} onChange={(n) => setX({ ...x, task_minutes: n })} />
      </div>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ limits: x })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function SandboxTab({ s, onSave, status }: { s: Settings; onSave: (p: Record<string, unknown>) => void; status: Status | null }) {
  const [x, setX] = useState(s.sandbox);
  return (
    <div className="card space-y-4 p-5">
      <p className="text-[13px] text-muted">Where <span className="font-mono">bash</span>, verify commands and skill scripts run. File tools are always confined to the project. Active now: <b>{status?.sandbox}</b>.</p>
      {(status?.sandbox === "unavailable" || status?.sandbox === "none") && <p className="rounded-md border border-warn/40 bg-warn/10 p-3 text-[13px] text-warn">{status.sandbox === "none" ? "Sandboxing is off: agent shell commands run with your full user permissions." : "No sandbox is available, so agent shell commands are refused. Install bubblewrap (apt install bubblewrap) or choose docker."}</p>}
      <div className="grid grid-cols-2 gap-4">
        <Field label="Mode"><select className="input" value={x.mode} onChange={(e) => setX({ ...x, mode: e.target.value })}>{["auto", "bwrap", "docker", "none"].map((m) => <option key={m}>{m}</option>)}</select></Field>
        <Num label="Command timeout (s)" value={x.timeout} onChange={(n) => setX({ ...x, timeout: n })} />
      </div>
      {x.mode === "docker" && <Field label="Docker image"><input className="input font-mono" value={x.docker_image} onChange={(e) => setX({ ...x, docker_image: e.target.value })} /></Field>}
      <Field label="Read-only binds" hint="bwrap hides $HOME; expose tool folders such as ~/.nvm or ~/.cargo here, one per line.">
        <textarea className="input min-h-20 font-mono text-[12px]" value={x.ro_binds.join("\n")} onChange={(e) => setX({ ...x, ro_binds: e.target.value.split("\n").map((l) => l.trim()).filter(Boolean) })} />
      </Field>
      <label className="flex items-center gap-2 text-[13px]"><Toggle on={x.network} onChange={(v) => setX({ ...x, network: v })} /> Network access inside the sandbox</label>
      <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ sandbox: x })}><Save size={14} /> Apply</button></div>
    </div>
  );
}

function AuditLog() {
  const [rows, setRows] = useState<AuditEntry[]>([]);
  useEffect(() => { api.audit().then(setRows).catch(() => undefined); }, []);
  return (
    <div className="card p-4">
      <div className="label mb-2">Audit log</div>
      {rows.length === 0 && <p className="text-[13px] text-faint">No changes recorded yet.</p>}
      <div className="max-h-72 divide-y divide-line overflow-y-auto font-mono text-[11.5px]">
        {rows.map((r) => <div key={r.id} className="flex gap-3 py-1.5"><span className="w-36 shrink-0 text-faint">{new Date(r.ts * 1000).toLocaleString()}</span><span className="w-28 shrink-0 truncate">{r.data.who}</span><span className="w-12 shrink-0 text-muted">{r.data.method}</span><span className="truncate">{r.data.path}</span></div>)}
      </div>
    </div>
  );
}

function AccessTab() {
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [fresh, setFresh] = useState("");
  const load = () => api.keys().then(setKeys).catch(() => undefined);
  useEffect(() => { void load(); }, []);
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted">Service API keys are for scripts and integrations and act as an admin; people should get a member token under Members instead. On loopback the server needs no token. Each key belongs to this workspace, whose projects, agents and data are isolated from other workspaces (create keys for other tenants with <span className="font-mono">stage1 key --workspace NAME</span>).</p>
      <button className="btn-primary" onClick={async () => { const n = prompt("Key name:"); if (n) { const r = await act(() => api.newKey(n)); if (r) { setFresh(r.key); void load(); } } }}><KeyRound size={14} /> Create API key</button>
      {fresh && <div className="card flex items-center gap-2 border-ok/40 p-3"><code className="min-w-0 flex-1 truncate font-mono text-[12px]">{fresh}</code>
        <button className="btn-ghost" onClick={() => { void navigator.clipboard.writeText(fresh); toast("Copied"); }}><Copy size={14} /></button><span className="text-[12px] text-warn">shown once</span></div>}
      {keys.map((k) => (
        <div key={k.id} className="card flex items-center gap-3 p-3 text-[13px]">
          <KeyRound size={14} className="text-faint" /><span className="font-medium">{k.name}</span><span className="font-mono text-[12px] text-faint">{k.prefix}…</span>
          <span className="flex-1 text-right text-[12px] text-faint">{ago(k.created)}</span>
          <button className="btn-ghost px-1.5 hover:text-bad" onClick={async () => { if (confirm("Revoke this key?") && await act(() => api.deleteKey(k.id))) void load(); }}><Trash2 size={14} /></button>
        </div>
      ))}
      <AuditLog />
    </div>
  );
}

function SystemTab({ status }: { status: Status | null }) {
  if (!status) return null;
  const rows: [string, string, boolean?][] = [
    ["Version", status.version], ["Workspace", status.tenant], ["Uptime", `${Math.round(status.uptime / 60)} min`],
    ["Database", status.database], ["Event bus", `${status.bus.kind}${status.bus.healthy ? "" : " (unhealthy)"}`, status.bus.healthy],
    ["Sandbox", status.sandbox, !["none", "unavailable"].includes(status.sandbox)], ["Orchestrator", status.orchestrator.state, status.orchestrator.state === "running"],
    ["MCP SDK", status.mcp_available ? "installed" : "not installed", status.mcp_available],
    ...Object.entries(status.providers).map(([k, v]) => [`Provider ${k}`, v.ok ? `${v.count} models` : v.error ?? "unreachable", v.ok] as [string, string, boolean]),
  ];
  return (
    <div className="card divide-y divide-line">
      {rows.map(([k, v, ok]) => (
        <div key={k} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
          {ok !== undefined && <Dot tone={ok ? "ok" : "warn"} />}<span className="w-40 text-muted">{k}</span><span className="min-w-0 flex-1 truncate font-mono text-[12.5px]">{v}</span>
        </div>
      ))}
      <div className="px-4 py-2.5 text-[12px] text-faint">Prometheus metrics at <span className="font-mono">/metrics</span> · health at <span className="font-mono">/healthz</span>, <span className="font-mono">/readyz</span> · API docs at <a className="text-brand underline" href="/api/docs" target="_blank">/api/docs</a></div>
    </div>
  );
}

const ROLE_HELP: Record<MemberRole, string> = {
  owner: "everything, including other owners",
  admin: "configure agents, settings, extensions, projects and members",
  member: "chat with the team, create and steer tasks, goals and ideas, edit files",
  viewer: "read-only: follow chats, the board and goals",
};

function MembersTab({ s, onSave }: { s: Settings; onSave: (p: Record<string, unknown>) => void }) {
  const store = useStore();
  const [members, setMembers] = useState<Member[]>([]);
  const [name, setName] = useState("");
  const [role, setRole] = useState<MemberRole>("member");
  const [fresh, setFresh] = useState<{ name: string; token: string } | null>(null);
  const [ws, setWs] = useState(s.workspace);
  const load = () => api.members().then((r) => setMembers(r.members)).catch(() => undefined);
  useEffect(() => { void load(); }, [store.online.length]); // eslint-disable-line react-hooks/exhaustive-deps
  useRefresh(["members"], () => void load());
  const add = async () => {
    const r = await act(() => api.addMember({ name: name.trim(), role }), "Member added");
    if (r) { setFresh({ name: r.member.name, token: r.token }); setName(""); void load(); }
  };
  return (
    <div className="space-y-4">
      <div className="card space-y-3 p-5">
        <div className="font-medium">Workspace</div>
        <p className="text-[13px] text-muted">A workspace is shared by its human members and its agent team: the same projects, chats, board, goals and memory. Everyone sees who is online and who said what.</p>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Name"><input className="input" value={ws.name} disabled={!store.canAdmin} onChange={(e) => setWs({ ...ws, name: e.target.value })} /></Field>
        </div>
        <label className="flex items-center gap-2 text-[13px]"><Toggle on={ws.allow_viewer_chat} onChange={(v) => setWs({ ...ws, allow_viewer_chat: v })} /> Viewers may chat with the agents</label>
        {store.canAdmin && <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ workspace: ws })}><Save size={14} /> Apply</button></div>}
      </div>

      {store.canAdmin && (
        <div className="card space-y-3 p-5">
          <div className="font-medium">Add a person</div>
          <div className="flex gap-2">
            <input className="input flex-1" placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && name.trim() && add()} />
            <select className="input w-32" value={role} onChange={(e) => setRole(e.target.value as MemberRole)}>
              {(["viewer", "member", "admin", "owner"] as MemberRole[]).filter((r) => r !== "owner" || store.me?.role === "owner").map((r) => <option key={r}>{r}</option>)}
            </select>
            <button className="btn-primary" disabled={!name.trim()} onClick={add}><UserPlus size={14} /> Add</button>
          </div>
          <p className="text-[12px] text-faint">{role}: {ROLE_HELP[role]}. They sign in with the token shown once after you add them.</p>
          {fresh && (
            <div className="card flex items-center gap-2 border-ok/40 p-3">
              <span className="text-[12.5px] text-muted">{fresh.name}'s token</span>
              <code className="min-w-0 flex-1 truncate font-mono text-[12px]">{fresh.token}</code>
              <button className="btn-ghost" onClick={() => { void navigator.clipboard.writeText(fresh.token); toast("Copied"); }}><Copy size={14} /></button>
              <span className="text-[12px] text-warn">shown once</span>
            </div>
          )}
        </div>
      )}

      <div className="card divide-y divide-line">
        {members.length === 0 && <p className="p-4 text-[13px] text-faint">No members yet. {store.me?.synthetic ? "You are signed in as the local owner or with the admin token." : ""}</p>}
        {members.map((m) => (
          <div key={m.id} className="flex items-center gap-3 px-4 py-2.5 text-[13px]">
            <MemberAvatar name={m.name} color={m.color} size={26} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 font-medium">{m.name}{m.id === store.me?.id && <span className="chip">you</span>}{m.disabled && <span className="chip text-faint">disabled</span>}</div>
              <div className="text-[11.5px] text-faint">{m.online ? <span className="text-ok">online now</span> : m.last_seen ? `seen ${ago(m.last_seen)}` : "never signed in"} · <span className="font-mono">{m.prefix}…</span></div>
            </div>
            {store.canAdmin ? (
              <>
                <select className="input w-28 py-1" value={m.role} onChange={async (e) => { if (await act(() => api.editMember(m.id, { role: e.target.value as MemberRole }), "Role changed")) void load(); }}>
                  {(["viewer", "member", "admin", "owner"] as MemberRole[]).map((r) => <option key={r} disabled={r === "owner" && store.me?.role !== "owner"}>{r}</option>)}
                </select>
                <Toggle on={!m.disabled} onChange={async (v) => { if (await act(() => api.editMember(m.id, { disabled: !v }))) void load(); }} />
                <button className="btn-ghost px-1.5 hover:text-bad" title="Remove" onClick={async () => { if (confirm(`Remove ${m.name}? Their token stops working.`) && await act(() => api.removeMember(m.id), "Removed")) void load(); }}><Trash2 size={14} /></button>
              </>
            ) : <span className="chip">{m.role}</span>}
          </div>
        ))}
      </div>
      {store.me && !store.me.synthetic && (
        <button className="btn-outline" onClick={async () => { if (!confirm("Replace your token? The current one stops working on every device.")) return; const r = await act(() => api.rotateMyToken()); if (r) { setFresh({ name: "Your new", token: r.token }); } }}><KeyRound size={14} /> Rotate my token</button>
      )}
    </div>
  );
}

const ROLE_LABEL: Record<string, string> = {
  lead: "Lead", planner: "Planner", executor: "Builder", researcher: "Researcher", tester: "Tester",
  evaluator: "Reviewer", troubleshooter: "Troubleshooter", specialist: "Specialists",
};
const ROUTABLE: AgentRole[] = ["researcher", "executor", "tester", "troubleshooter", "specialist", "planner"];

function FlowTab({ s, onSave }: { s: Settings; onSave: (p: Record<string, unknown>) => void }) {
  const store = useStore();
  const [f, setF] = useState<Flow>(s.flow);
  const set = (p: Partial<Flow>) => setF({ ...f, ...p });
  const toggleRoute = (src: string, dst: string) => {
    const cur = f.routes[src] ?? [];
    set({ routes: { ...f.routes, [src]: cur.includes(dst) ? cur.filter((x) => x !== dst) : [...cur, dst] } });
  };
  const byRole = (r: string) => store.agents.find((a) => a.role === r && a.enabled);
  return (
    <div className="space-y-4">
      <div className="card space-y-4 p-5">
        <div className="flex items-center justify-between">
          <div><div className="font-medium">Strict flow control</div>
            <div className="text-[12.5px] text-muted">Hand-offs are enforced, not just suggested: each role loses the tools that belong to another role, and can only delegate along the routes below.</div></div>
          <Toggle on={f.strict} onChange={(v) => set({ strict: v })} />
        </div>
        <div className="rounded-lg border border-line/70 bg-raised/40 p-3 text-[12.5px] text-muted">
          <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-ink">
            {["lead", "planner", "researcher", "executor", "tester", "evaluator"].map((r, i) => (
              <span key={r} className="flex items-center gap-1.5">{i > 0 && <ArrowRight size={12} className="text-faint" />}<AgentAvatar agent={byRole(r)} size={18} />{ROLE_LABEL[r]}</span>
            ))}
            <span className="ml-2 flex items-center gap-1.5 text-faint">· on repeated failure <AgentAvatar agent={byRole("troubleshooter")} size={18} /> Troubleshooter</span>
          </div>
          The Lead talks with you and routes. <span className="font-mono">plan_work</span> sends multi-step work to the Planner, whose tasks carry research questions, order and checks. The Researcher answers questions before the build, the Builder builds, the Tester validates tasks without a verify command, the Reviewer judges, and the Troubleshooter takes over after repeated failures.
        </div>
        <div className="grid grid-cols-2 gap-4">
          <Num label="Lead: direct tasks per turn" hint="More than this and it must call plan_work." value={f.lead_direct_tasks} onChange={(n) => set({ lead_direct_tasks: n })} />
          <div />
          <Num label="Builder research budget" hint="Read/search calls since its last change before it is told to ask the Researcher. 0 = off." value={f.research_budget} onChange={(n) => set({ research_budget: n })} />
          <Num label="Builder research hard limit" hint="…before exploration tools refuse. 0 = off." value={f.research_hard_limit} onChange={(n) => set({ research_hard_limit: n })} />
        </div>
        <div className="space-y-2 text-[13px]">
          <label className="flex items-center gap-2"><Toggle on={f.research_stage} onChange={(v) => set({ research_stage: v })} /> Research stage: tasks with research questions go to the Researcher before the Builder</label>
          <label className="flex items-center gap-2"><Toggle on={f.test_stage} onChange={(v) => set({ test_stage: v })} /> Test stage: the Tester validates tasks that have no verify command (and may add one)</label>
          <label className="flex items-center gap-2"><Toggle on={f.lead_hands_on} onChange={(v) => set({ lead_hands_on: v })} /> Let the Lead edit files and run commands itself</label>
          <label className="flex items-center gap-2"><Toggle on={f.plans_need_approval} onChange={(v) => set({ plans_need_approval: v })} /> Plans need human approval (tasks from plan_work start as proposed)</label>
        </div>
      </div>

      <div className="card p-5">
        <div className="mb-1 font-medium">Delegation routes</div>
        <p className="mb-3 text-[12.5px] text-muted">Who may hand work to whom with <span className="font-mono">delegate</span>. The Lead reaches the Planner through <span className="font-mono">plan_work</span>; the Reviewer is called by the orchestrator.</p>
        <div className="overflow-x-auto">
          <table className="w-full text-[12.5px]">
            <thead><tr className="text-faint"><th className="py-1 text-left font-medium">from ↓ / to →</th>{ROUTABLE.map((d) => <th key={d} className="px-2 py-1 font-medium">{ROLE_LABEL[d]}</th>)}</tr></thead>
            <tbody>
              {["lead", "planner", "executor", "researcher", "tester", "troubleshooter", "specialist"].map((src) => (
                <tr key={src} className="border-t border-line/60">
                  <td className="py-1.5 text-muted">{ROLE_LABEL[src]}</td>
                  {ROUTABLE.map((dst) => (
                    <td key={dst} className="px-2 py-1.5 text-center">
                      {src === dst || (src === "lead" && dst === "planner") ? <span className="text-faint">–</span>
                        : <input type="checkbox" className="accent-brand" checked={(f.routes[src] ?? []).includes(dst)} onChange={() => toggleRoute(src, dst)} />}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {store.canAdmin && <div className="flex justify-end"><button className="btn-primary" onClick={() => onSave({ flow: f })}><Save size={14} /> Apply</button></div>}
    </div>
  );
}
