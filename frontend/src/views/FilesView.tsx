import clsx from "clsx";
import { ChevronRight, File, FilePlus, Folder, FolderOpen, MessageSquare, Save, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { act, Empty, Markdown } from "../components/ui";
import { api, type FileContent, type FileEntry } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

function Tree({ path, depth, open, onOpen, selected, version }: { path: string; depth: number; open: Set<string>; onOpen: (e: FileEntry) => void; selected: string; version: number }) {
  const store = useStore();
  const [items, setItems] = useState<FileEntry[]>([]);
  useEffect(() => { api.tree(store.project, path).then(setItems).catch(() => setItems([])); }, [path, store.project, version]);
  return (
    <>
      {items.map((e) => (
        <div key={e.path}>
          <button onClick={() => onOpen(e)} style={{ paddingLeft: 8 + depth * 14 }}
            className={clsx("flex w-full items-center gap-1.5 rounded-md py-1 pr-2 text-left text-[13px] hover:bg-raised", selected === e.path && "bg-raised text-ink", !e.dir && "text-muted")}>
            {e.dir ? <ChevronRight size={12} className={clsx("shrink-0 text-faint transition", open.has(e.path) && "rotate-90")} /> : <span className="w-3" />}
            {e.dir ? (open.has(e.path) ? <FolderOpen size={14} className="shrink-0 text-brand" /> : <Folder size={14} className="shrink-0 text-brand" />) : <File size={14} className="shrink-0 text-faint" />}
            <span className="truncate">{e.name}</span>
          </button>
          {e.dir && open.has(e.path) && <Tree path={e.path} depth={depth + 1} open={open} onOpen={onOpen} selected={selected} version={version} />}
        </div>
      ))}
    </>
  );
}

function CsvTable({ text }: { text: string }) {
  const rows = text.split(/\r?\n/).filter(Boolean).slice(0, 300).map((l) => l.split(","));
  return (
    <table className="min-w-full text-[12px]">
      <tbody>{rows.map((r, i) => <tr key={i} className={clsx("border-b border-line/60", i === 0 && "font-semibold")}>{r.map((c, j) => <td key={j} className="whitespace-nowrap px-2 py-1">{c}</td>)}</tr>)}</tbody>
    </table>
  );
}

export function FilesView({ onDiscuss }: { onDiscuss: (text: string) => void }) {
  const store = useStore();
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [sel, setSel] = useState("");
  const [file, setFile] = useState<FileContent | null>(null);
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState(false);
  const [version, setVersion] = useState(0);
  const upRef = useRef<HTMLInputElement>(null);
  const dirty = file?.kind === "text" && draft !== file.text;

  const load = (p: string) => api.readFile(store.project, p).then((f) => { setFile(f); setDraft(f.text ?? ""); }).catch(() => setFile(null));
  useRefresh(["files"], () => { setVersion((v) => v + 1); if (sel && !dirty) void load(sel); });

  const onOpen = (e: FileEntry) => {
    if (e.dir) { setOpen((o) => { const n = new Set(o); n.has(e.path) ? n.delete(e.path) : n.add(e.path); return n; }); return; }
    if (dirty && !confirm("Discard unsaved changes?")) return;
    setSel(e.path); setPreview(/\.(md|markdown)$/i.test(e.path)); void load(e.path);
  };
  const save = async () => {
    const r = await act(() => api.writeFile(store.project, sel, draft, file?.mtime), "Saved");
    if (r) setFile((f) => (f ? { ...f, text: draft, mtime: r.mtime } : f));
  };
  const dir = sel.includes("/") ? sel.slice(0, sel.lastIndexOf("/")) : "";

  return (
    <div className="flex min-w-0 flex-1">
      <div className="flex w-72 shrink-0 flex-col border-r border-line">
        <div className="h-view !px-3">
          <h1 className="flex-1 text-[15px] font-semibold">Files</h1>
          <button className="btn-ghost px-1.5" title="New file" onClick={async () => { const p = prompt("New file path:", dir ? `${dir}/` : ""); if (p && await act(() => api.writeFile(store.project, p, ""))) { setVersion((v) => v + 1); setSel(p); void load(p); } }}><FilePlus size={15} /></button>
          <button className="btn-ghost px-1.5" title="Upload" onClick={() => upRef.current?.click()}><Upload size={15} /></button>
          <input ref={upRef} type="file" multiple hidden onChange={async (e) => { for (const f of Array.from(e.target.files ?? [])) await act(() => api.upload(store.project, dir, f), `Uploaded ${f.name}`); setVersion((v) => v + 1); e.target.value = ""; }} />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2"><Tree path="" depth={0} open={open} onOpen={onOpen} selected={sel} version={version} /></div>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        {!sel || !file ? <Empty icon={Folder} title="Pick a file">Agents' edits show up here live. Markdown, CSV, PDF, Word, PowerPoint, Excel and notebooks are rendered.</Empty> : (
          <>
            <div className="h-view">
              <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{sel}{dirty && <span className="text-warn"> ●</span>}</span>
              {/\.(md|markdown)$/i.test(sel) && <button className="btn-ghost py-1 text-[12px]" onClick={() => setPreview((p) => !p)}>{preview ? "Edit" : "Preview"}</button>}
              <button className="btn-ghost py-1 text-[12px]" onClick={() => onDiscuss(`About \`${sel}\`: `)}><MessageSquare size={13} /> Discuss</button>
              {file.kind === "text" && <button className="btn-primary py-1" disabled={!dirty} onClick={save}><Save size={13} /> Save</button>}
              <button className="btn-ghost px-1.5 hover:text-bad" onClick={async () => { if (confirm(`Delete ${sel}?`) && await act(() => api.deleteFile(store.project, sel))) { setSel(""); setFile(null); setVersion((v) => v + 1); } }}><Trash2 size={14} /></button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto">
              {file.kind === "text" && preview ? <div className="mx-auto max-w-3xl p-6"><Markdown>{draft}</Markdown></div>
                : file.kind === "text" && /\.csv$/i.test(sel) && !dirty ? <div className="p-4"><CsvTable text={draft} /></div>
                : file.kind === "text" ? (
                  <textarea className="h-full w-full resize-none bg-bg p-4 font-mono text-[12.5px] leading-relaxed text-ink focus:outline-none" spellCheck={false} value={draft}
                    onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "s") { e.preventDefault(); void save(); } }} />
                ) : file.kind === "document" ? <pre className="whitespace-pre-wrap p-6 font-mono text-[12.5px]">{file.text}</pre>
                : file.kind === "media" ? (
                  <div className="flex h-full items-center justify-center p-6">
                    {file.mime.startsWith("image/") ? <img src={api.rawUrl(store.project, sel)} alt={sel} className="max-h-full max-w-full rounded-lg border border-line" />
                      : file.mime.startsWith("audio/") ? <audio controls src={api.rawUrl(store.project, sel)} />
                      : <video controls src={api.rawUrl(store.project, sel)} className="max-h-full max-w-full" />}
                  </div>
                ) : <Empty icon={File} title="Binary file">{(file.size / 1024).toFixed(1)} KB · {file.mime || "unknown type"}</Empty>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
