import { Brain, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { act, AgentAvatar, ago, Empty } from "../components/ui";
import { api, type MemoryItem } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

const KINDS = ["", "fact", "lesson", "episode", "preference"];

export function MemoryView() {
  const store = useStore();
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [text, setText] = useState("");
  const [newKind, setNewKind] = useState("fact");
  const load = () => api.memory(store.project, q, kind).then(setItems).catch(() => undefined);
  useRefresh(["memory"], () => { void load(); });
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [q, kind]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view">
        <h1 className="text-[15px] font-semibold">Memory</h1>
        <span className="text-[12.5px] text-faint">Facts, lessons the Reviewer distils from tasks, task episodes and your preferences. Relevant ones are given to every agent.</span>
        <div className="flex-1" />
        <button className="btn-ghost" title="Embed memories that are not indexed yet" onClick={() => act(() => api.reindex(), "Re-indexed").then(load)}><RefreshCw size={14} /></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <div className="mx-auto max-w-3xl space-y-4">
          <div className="flex gap-2">
            <div className="relative flex-1"><Search size={14} className="absolute left-3 top-2.5 text-faint" /><input className="input pl-9" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Semantic search…" /></div>
            <select className="input w-36" value={kind} onChange={(e) => setKind(e.target.value)}>{KINDS.map((k) => <option key={k} value={k}>{k || "all kinds"}</option>)}</select>
          </div>
          <div className="card flex gap-2 p-2">
            <select className="input w-32" value={newKind} onChange={(e) => setNewKind(e.target.value)}>{KINDS.slice(1).map((k) => <option key={k}>{k}</option>)}</select>
            <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Teach the team something durable…"
              onKeyDown={async (e) => { if (e.key === "Enter" && text.trim() && await act(() => api.addMemory({ project: store.project, text, kind: newKind }))) { setText(""); void load(); } }} />
            <button className="btn-outline" disabled={!text.trim()} onClick={async () => { if (await act(() => api.addMemory({ project: store.project, text, kind: newKind }))) { setText(""); void load(); } }}><Plus size={14} /></button>
          </div>
          {items.length === 0 ? <Empty icon={Brain} title={q ? "No matches" : "No memories yet"} /> : (
            <div className="space-y-2">
              {items.map((m) => (
                <div key={m.id} className="card group flex items-start gap-3 p-3">
                  <AgentAvatar agent={store.agentMap[m.by]} size={22} />
                  <div className="min-w-0 flex-1">
                    <div className="mb-0.5 flex items-center gap-2 text-[11px] text-faint">
                      <span className="chip border-line text-muted">{m.kind}</span>
                      {!m.project && <span>all projects</span>}
                      {!m.indexed && <span title="Not embedded yet: found by keywords only">keywords only</span>}
                      {m.score !== undefined && <span>score {m.score.toFixed(2)}</span>}
                      <span className="ml-auto">{ago(m.created)}</span>
                    </div>
                    <p className="whitespace-pre-wrap text-[13.5px]">{m.text}</p>
                  </div>
                  <button className="btn-ghost hidden px-1.5 hover:text-bad group-hover:inline-flex" onClick={async () => { if (await act(() => api.forget(m.id))) void load(); }}><Trash2 size={14} /></button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
