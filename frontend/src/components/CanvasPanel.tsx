import clsx from "clsx";
import { ArrowLeft, Eye, FileDown, History, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type CanvasDoc, type CanvasMeta } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";
import { act, AgentAvatar, ago, Markdown } from "./ui";

export function CanvasPanel() {
  const store = useStore();
  const [docs, setDocs] = useState<CanvasMeta[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  useRefresh(["canvas"], () => { api.canvasList(store.project).then(setDocs).catch(() => undefined); });

  if (open) return <CanvasEditor id={open} onBack={() => setOpen(null)} />;
  return (
    <div className="space-y-2 p-3">
      <button className="btn-outline w-full" onClick={async () => {
        const d = await act(() => api.createCanvas({ project: store.project, title: "Untitled", kind: "markdown", content: "" }));
        if (d) setOpen(d.id);
      }}><Plus size={14} /> New document</button>
      {docs.length === 0 && <p className="py-6 text-center text-[13px] text-faint">Agents write plans, specs and reports here. You can edit them; agents re-read your edits.</p>}
      {docs.map((d) => (
        <button key={d.id} onClick={() => setOpen(d.id)} className="card flex w-full items-center gap-2.5 px-3 py-2 text-left hover:border-faint">
          <AgentAvatar agent={store.agentMap[d.by]} size={20} />
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13px] font-medium">{d.title}</div>
            <div className="text-[11px] text-faint">{d.kind} · {d.size} chars · {ago(d.updated)}{d.versions ? ` · v${d.versions + 1}` : ""}</div>
          </div>
        </button>
      ))}
    </div>
  );
}

function CanvasEditor({ id, onBack }: { id: string; onBack: () => void }) {
  const store = useStore();
  const [doc, setDoc] = useState<CanvasDoc | null>(null);
  const [mode, setMode] = useState<"view" | "edit">("view");
  const [draft, setDraft] = useState("");
  const [title, setTitle] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const load = () => api.canvas(id).then((d) => { setDoc(d); setDraft(d.content); setTitle(d.title); }).catch(() => undefined);
  useRefresh(["canvas"], () => { if (mode === "view") void load(); });
  useEffect(() => { void load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!doc) return null;
  const shown = version !== null ? doc.versions[version].content : doc.content;

  const save = async () => {
    const d = await act(() => api.editCanvas(id, { content: draft, title }), "Saved: agents will see your edits");
    if (d) { setDoc(d); setMode("view"); }
  };
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-1 border-b border-line px-2 py-1.5">
        <button onClick={onBack} className="btn-ghost px-1.5"><ArrowLeft size={14} /></button>
        {mode === "edit" ? <input className="input h-7 flex-1 py-0" value={title} onChange={(e) => setTitle(e.target.value)} />
          : <div className="min-w-0 flex-1 truncate text-[13px] font-medium">{doc.title}</div>}
        {doc.versions.length > 0 && mode === "view" && (
          <select className="input h-7 w-auto py-0 text-[12px]" value={version ?? ""} onChange={(e) => setVersion(e.target.value === "" ? null : Number(e.target.value))} title="Version history">
            <option value="">latest</option>
            {doc.versions.map((v, i) => <option key={i} value={i}>v{i + 1} · {store.agentMap[v.by]?.name ?? v.by} · {ago(v.ts)}</option>).reverse()}
          </select>
        )}
        {mode === "view" ? <button className="btn-ghost px-1.5" onClick={() => { setDraft(doc.content); setMode("edit"); }} title="Edit"><Pencil size={14} /></button>
          : <button className="btn-ghost px-1.5" onClick={() => setMode("view")} title="Preview"><Eye size={14} /></button>}
        <button className="btn-ghost px-1.5" title="Save as a project file" onClick={async () => {
          const path = prompt("Save to project path:", `docs/${doc.title.replace(/[^\w.-]+/g, "-").toLowerCase()}.${doc.kind === "html" ? "html" : "md"}`);
          if (path) await act(() => api.saveCanvas(id, path), `Saved to ${path}`);
        }}><FileDown size={14} /></button>
        <button className="btn-ghost px-1.5 hover:text-bad" title="Delete" onClick={async () => { if (confirm("Delete this document?") && await act(() => api.deleteCanvas(id))) onBack(); }}><Trash2 size={14} /></button>
      </div>
      {version !== null && <div className="flex items-center gap-2 border-b border-line bg-warn/10 px-3 py-1 text-[12px] text-warn"><History size={12} /> Viewing an old version
        <button className="ml-auto underline" onClick={async () => { const d = await act(() => api.editCanvas(id, { content: shown }), "Version restored"); if (d) { setDoc(d); setVersion(null); } }}>restore</button></div>}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {mode === "edit" ? (
          <div className="flex h-full flex-col">
            <textarea className="min-h-0 flex-1 resize-none bg-bg p-3 font-mono text-[12.5px] leading-relaxed text-ink focus:outline-none" value={draft} onChange={(e) => setDraft(e.target.value)} />
            <div className="flex justify-end gap-2 border-t border-line p-2">
              <button className="btn-ghost" onClick={() => setMode("view")}>Cancel</button>
              <button className="btn-primary" onClick={save}>Save</button>
            </div>
          </div>
        ) : doc.kind === "html" ? (
          <iframe title={doc.title} sandbox="allow-scripts" srcDoc={shown} className="h-full w-full bg-white" />
        ) : doc.kind === "code" ? (
          <pre className={clsx("whitespace-pre-wrap p-3 font-mono text-[12.5px]")}>{shown}</pre>
        ) : (
          <div className="p-4"><Markdown>{shown || "*Empty document*"}</Markdown></div>
        )}
      </div>
    </div>
  );
}
