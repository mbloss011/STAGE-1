import clsx from "clsx";
import { Check, Lightbulb, ListPlus, MessageSquare, Plus, Sparkles, Target, Trash2, X } from "lucide-react";
import { useState } from "react";
import { act, AgentAvatar, ago, Empty, Field, Modal, Spinner } from "../components/ui";
import { api, type Idea } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

export function IdeasView({ onDiscuss }: { onDiscuss: (text: string) => void }) {
  const store = useStore();
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [show, setShow] = useState<"new" | "all">("new");
  useRefresh(["ideas"], () => { api.ideas(store.project).then(setIdeas).catch(() => undefined); });
  const list = ideas.filter((i) => show === "all" || i.status === "new");
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view">
        <h1 className="text-[15px] font-semibold">Ideas</h1>
        <span className="text-[12.5px] text-faint">The Lead fills this inbox on the orchestrator's heartbeat. Nothing runs until you promote it.</span>
        <div className="flex-1" />
        <select className="input w-auto py-1" value={show} onChange={(e) => setShow(e.target.value as "new" | "all")}><option value="new">Inbox</option><option value="all">All</option></select>
        <button className="btn-outline" onClick={() => setAdding(true)}><Plus size={14} /> Add</button>
        <button className="btn-primary" disabled={busy} onClick={async () => { setBusy(true); await act(() => api.brainstorm(store.project), "New ideas in the inbox"); setBusy(false); }}>
          {busy ? <Spinner /> : <Sparkles size={14} />} Brainstorm
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {list.length === 0 ? <Empty icon={Lightbulb} title="Inbox zero">Click Brainstorm to have the Lead propose next steps for this project.</Empty> : (
          <div className="mx-auto grid max-w-5xl gap-3 md:grid-cols-2">
            {list.map((i) => (
              <div key={i.id} className={clsx("card flex flex-col p-4", i.status !== "new" && "opacity-60")}>
                <div className="mb-2 flex items-center gap-2">
                  <span className={clsx("chip", i.size === "goal" ? "border-violet/40 bg-violet/10 text-violet" : "border-info/40 bg-info/10 text-info")}>{i.size}-sized</span>
                  {i.status !== "new" && <span className="chip border-line text-faint">{i.status}</span>}
                  <span className="ml-auto flex items-center gap-1.5 text-[11px] text-faint">{i.by !== "user" && <AgentAvatar agent={store.agentMap[i.by]} size={16} />}{ago(i.created)}</span>
                </div>
                <div className="text-[14px] font-medium">{i.title}</div>
                {i.detail && <p className="mt-1 flex-1 whitespace-pre-wrap text-[13px] text-muted">{i.detail}</p>}
                {i.status === "new" && (
                  <div className="mt-3 flex flex-wrap gap-1 border-t border-line pt-3">
                    <button className="btn-outline py-1 text-[12px]" onClick={() => act(() => api.promote(i.id, "task"), "Queued as a task")}><ListPlus size={13} /> Task</button>
                    <button className="btn-outline py-1 text-[12px]" onClick={() => act(() => api.promote(i.id, "goal"), "Created a goal")}><Target size={13} /> Goal</button>
                    <button className="btn-ghost py-1 text-[12px]" onClick={() => onDiscuss(`Let's discuss this idea: ${i.title}\n\n${i.detail}`)}><MessageSquare size={13} /> Discuss</button>
                    <button className="btn-ghost ml-auto py-1 text-[12px]" title="Dismiss" onClick={() => act(() => api.editIdea(i.id, { status: "dismissed" }))}><X size={13} /></button>
                    <button className="btn-ghost py-1 text-[12px] hover:text-bad" title="Delete" onClick={() => act(() => api.deleteIdea(i.id))}><Trash2 size={13} /></button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
      <AddIdea open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}

function AddIdea({ open, onClose }: { open: boolean; onClose: () => void }) {
  const store = useStore();
  const [title, setTitle] = useState("");
  const [detail, setDetail] = useState("");
  const [size, setSize] = useState<"task" | "goal">("task");
  return (
    <Modal open={open} onClose={onClose} title="Add idea" footer={<><button className="btn-ghost" onClick={onClose}>Cancel</button>
      <button className="btn-primary" disabled={!title.trim()} onClick={async () => { if (await act(() => api.createIdea({ project: store.project, title, detail, size }))) { setTitle(""); setDetail(""); onClose(); } }}><Check size={14} /> Add</button></>}>
      <Field label="Idea"><input className="input" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Detail"><textarea className="input min-h-24" value={detail} onChange={(e) => setDetail(e.target.value)} /></Field>
      <Field label="Size"><select className="input" value={size} onChange={(e) => setSize(e.target.value as "task" | "goal")}><option value="task">task</option><option value="goal">goal</option></select></Field>
    </Modal>
  );
}
