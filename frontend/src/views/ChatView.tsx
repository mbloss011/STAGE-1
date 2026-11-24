import clsx from "clsx";
import { ArrowUp, Check, Circle, CircleDot, Cpu, KanbanSquare, Paperclip, PanelRightClose, PanelRightOpen, Square, Target, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ActivityFeed } from "../components/Activity";
import { CanvasPanel } from "../components/CanvasPanel";
import { Messages } from "../components/Messages";
import { LogoFull } from "../components/Sidebar";
import { act, AgentAvatar, Spinner, Tabs, toast } from "../components/ui";
import { api, type Agent } from "../lib/api";
import { go } from "../lib/nav";
import { useStore } from "../lib/store";

const EXAMPLES = [
  "Give me a tour of this project: structure, how to run it, and what looks unfinished.",
  "@researcher compare three approaches for adding auth to this app and write the comparison to the canvas.",
  "Plan and build a test suite for this project: research the gaps, write the tests, validate them.",
];

export function ChatView({ sid, onNew }: { sid: string | null; onNew: (agent?: string) => Promise<void> }) {
  const store = useStore();
  const chat = sid ? store.chats[sid] : undefined;
  const [dock, setDock] = useState<"plan" | "canvas" | "activity">("plan");
  const [dockOpen, setDockOpen] = useState(() => { try { return localStorage.getItem("aistack.dock") !== "0"; } catch { return true; } });
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  useEffect(() => { if (sid && !chat) store.loadChat(sid).catch(() => go("chat")); }, [sid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { store.setViewing(sid); return () => store.setViewing(null); }, [sid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { try { localStorage.setItem("aistack.dock", dockOpen ? "1" : "0"); } catch { /* storage unavailable */ } }, [dockOpen]);
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [chat?.messages.length, chat?.stream.text, chat?.stream.reasoning]);

  const session = store.sessions.find((s) => s.id === sid) ?? chat?.session; // the list carries generated titles
  const run = sid ? store.live[sid] : undefined;
  const lead = store.agentMap[session?.agent || "lead"];
  const children = Object.values(store.live).filter((r) => r.parent === sid);

  if (!sid) return <Welcome onStart={async (text, agent) => { await onNew(agent); if (text) store.setDraft(text); }} />;
  if (!chat) return <div className="flex flex-1 items-center justify-center"><Spinner className="text-brand" /></div>;

  const readOnly = session?.kind !== "chat";
  return (
    <div className="flex min-w-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="h-view">
          {session?.kind === "task" && <KanbanSquare size={16} className="text-faint" />}
          {session?.kind === "goal" && <Target size={16} className="text-faint" />}
          {session?.kind === "sub" && <Users size={16} className="text-faint" />}
          <input className="min-w-0 flex-1 truncate bg-transparent text-[15px] font-semibold focus:outline-none" defaultValue={session?.title} key={session?.title}
            onBlur={(e) => e.target.value !== session?.title && sid && api.editSession(sid, { title: e.target.value }).then(() => store.refreshSessions())} />
          {session?.kind === "chat" && <LeadPicker sid={sid} current={session.agent || "lead"} />}
          {session?.parent && <button className="btn-ghost text-[12px]" onClick={() => go("chat", session.parent)}>↑ parent conversation</button>}
          {session?.kind === "task" && <button className="btn-ghost text-[12px]" onClick={() => go("board", session.ref)}>open task</button>}
          {chat.running && <button onClick={() => store.stop(sid)} className="btn-danger py-1 text-[12px]"><Square size={11} /> Stop</button>}
          <button onClick={() => setDockOpen((o) => !o)} className="btn-ghost px-1.5" title="Toggle side panel">{dockOpen ? <PanelRightClose size={16} /> : <PanelRightOpen size={16} />}</button>
        </div>
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" onScroll={(e) => { const el = e.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; }}>
          <div className="mx-auto max-w-3xl px-6 py-6">
            {chat.messages.length === 0 && !chat.running && (
              <div className="py-16 text-center text-[13px] text-faint">
                <AgentAvatar agent={lead} size={40} className="mx-auto mb-3" />
                Talking to <span style={{ color: lead?.color }}>{lead?.name}</span>. Mention a teammate with <span className="font-mono">@name</span> to hand them the message directly.
              </div>
            )}
            <Messages messages={chat.messages} stream={chat.stream} running={chat.running} runningAgent={run?.agent ?? session?.agent} onOpenSession={(s) => go("chat", s)} />
          </div>
        </div>
        <Composer sid={sid} running={chat.running} disabled={readOnly && !chat.running} />
      </div>
      {dockOpen && (
        <aside className="flex w-[380px] shrink-0 flex-col border-l border-line bg-panel/40">
          <Tabs className="px-2" value={dock} onChange={setDock} tabs={[
            { id: "plan", label: "Plan", badge: children.length || undefined },
            { id: "canvas", label: "Canvas" },
            { id: "activity", label: "Activity" },
          ]} />
          <div className="min-h-0 flex-1 overflow-y-auto">
            {dock === "plan" && <PlanPanel plan={chat.plan} children={children} />}
            {dock === "canvas" && <CanvasPanel />}
            {dock === "activity" && <div className="px-3 py-2"><ActivityFeed events={store.activity} onOpen={(k, id) => go(k === "task" ? "board" : "chat", id)} /></div>}
          </div>
        </aside>
      )}
    </div>
  );
}

function PlanPanel({ plan, children }: { plan: { text: string; status: string }[]; children: { session: string; agent: string; tool: string; title: string }[] }) {
  const { agentMap } = useStore();
  const done = plan.filter((p) => p.status === "done").length;
  return (
    <div className="space-y-5 p-4">
      {children.length > 0 && (
        <div>
          <div className="label">Working for this chat</div>
          <div className="space-y-1.5">
            {children.map((c) => (
              <button key={c.session} onClick={() => go("chat", c.session)} className="card flex w-full items-center gap-2.5 px-3 py-2 text-left hover:border-faint">
                <AgentAvatar agent={agentMap[c.agent]} size={22} pulse />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium" style={{ color: agentMap[c.agent]?.color }}>{agentMap[c.agent]?.name}</div>
                  <div className="truncate font-mono text-[11px] text-faint">{c.tool || "thinking…"}</div>
                </div>
              </button>
            ))}
          </div>
        </div>
      )}
      <div>
        <div className="label flex items-center justify-between"><span>Plan</span>{plan.length > 0 && <span>{done}/{plan.length}</span>}</div>
        {plan.length === 0 ? <p className="text-[13px] text-faint">The agent keeps its todo list here for multi-step work.</p> : (
          <ul className="space-y-1.5">
            {plan.map((p, i) => (
              <li key={i} className="flex items-start gap-2 text-[13px]">
                {p.status === "done" ? <Check size={14} className="mt-0.5 shrink-0 text-ok" /> : p.status === "active" ? <CircleDot size={14} className="mt-0.5 shrink-0 animate-pulse text-brand" /> : <Circle size={14} className="mt-0.5 shrink-0 text-faint" />}
                <span className={clsx(p.status === "done" && "text-faint line-through")}>{p.text}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function LeadPicker({ sid, current }: { sid: string; current: string }) {
  const store = useStore();
  const [open, setOpen] = useState(false);
  const a = store.agentMap[current];
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} className="btn-outline py-1 text-[12.5px]" title="Who answers in this chat">
        <AgentAvatar agent={a} size={18} /> {a?.name ?? "Lead"}
      </button>
      {open && (
        <div className="card absolute right-0 top-full z-30 mt-1 w-64 animate-rise p-1" onMouseLeave={() => setOpen(false)}>
          {store.agents.filter((x) => x.enabled).map((x) => (
            <button key={x.id} className={clsx("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-raised", x.id === current && "bg-raised/70")}
              onClick={async () => { setOpen(false); await api.editSession(sid, { agent: x.id }); await store.loadChat(sid); await store.refreshSessions(); }}>
              <AgentAvatar agent={x} size={20} />
              <div className="min-w-0 flex-1"><div>{x.name}</div><div className="truncate text-[11px] text-faint">{x.description}</div></div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Composer({ sid, running, disabled }: { sid: string; running: boolean; disabled: boolean }) {
  const store = useStore();
  const [text, setText] = useState(() => store.draft);
  const [mention, setMention] = useState<{ q: string; i: number } | null>(null);
  const [uploading, setUploading] = useState(false);
  const [images, setImages] = useState<{ path: string; name: string }[]>([]);
  const ta = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (store.draft) { setText(store.draft); store.setDraft(""); } ta.current?.focus(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = ta.current;
    if (el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 260) + "px"; }
  }, [text]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && running) void store.stop(sid); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [running, sid, store]);

  const matches: Agent[] = useMemo(() => mention ? store.agents.filter((a) => a.enabled && (a.name.toLowerCase().startsWith(mention.q) || a.id.startsWith(mention.q))) : [], [mention, store.agents]);

  const submit = async () => {
    const t = text.trim();
    if (!t && !images.length) return;
    const imgs = images.map((x) => x.path);
    setText("");
    setImages([]);
    await store.send(sid, t, imgs);
  };
  const pick = (a: Agent) => {
    if (!mention) return;
    const before = text.slice(0, mention.i);
    const after = text.slice(mention.i + 1 + mention.q.length);
    setText(`${before}@${a.name.toLowerCase()} ${after.replace(/^\s+/, "")}`);
    setMention(null);
    ta.current?.focus();
  };
  const onChange = (v: string, caret: number) => {
    setText(v);
    const m = /(^|\s)@([\w-]*)$/.exec(v.slice(0, caret));
    setMention(m ? { q: m[2].toLowerCase(), i: caret - m[2].length - 1 } : null);
  };
  const attach = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    for (const f of Array.from(files)) {
      const r = await act(() => api.attach(sid, f));
      if (r?.image) setImages((xs) => [...xs, { path: r.path, name: r.name }]);
      else if (r) setText((t) => `${t}${t ? "\n\n" : ""}[Attached ${r.name} → ${r.path}]\n${r.preview.slice(0, 8000)}`);
    }
    setUploading(false);
  };

  if (disabled) return <div className="border-t border-line px-6 py-3 text-center text-[12.5px] text-faint"><Cpu size={12} className="mr-1 inline" />This transcript belongs to an orchestrated run. You can steer it while it is running.</div>;
  return (
    <div className="px-6 pb-5 pt-2">
      <div className="relative mx-auto max-w-3xl">
        {mention && matches.length > 0 && (
          <div className="card absolute bottom-full left-0 z-30 mb-2 w-72 animate-rise p-1">
            {matches.map((a) => (
              <button key={a.id} onMouseDown={(e) => { e.preventDefault(); pick(a); }} className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-raised">
                <AgentAvatar agent={a} size={20} /><span className="font-medium">{a.name}</span><span className="truncate text-[11px] text-faint">{a.role}</span>
              </button>
            ))}
          </div>
        )}
        <div className={clsx("card p-2 transition focus-within:border-brand/50", running && "border-warn/40")}
          onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void attach(e.dataTransfer.files); }}
          onPaste={(e) => { const fs = Array.from(e.clipboardData.files).filter((f) => f.type.startsWith("image/")); if (fs.length) { e.preventDefault(); const dt = new DataTransfer(); fs.forEach((f) => dt.items.add(f)); void attach(dt.files); } }}>
          {images.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-2 px-1">
              {images.map((im) => (
                <div key={im.path} className="group relative h-16 w-16 overflow-hidden rounded-lg border border-line bg-raised" title={im.name}>
                  <img src={api.rawUrl(store.project, im.path)} alt={im.name} className="h-full w-full object-cover" />
                  <button onClick={() => setImages((xs) => xs.filter((x) => x.path !== im.path))} title="Remove image"
                    className="absolute right-0.5 top-0.5 hidden h-5 w-5 items-center justify-center rounded-full bg-black/70 text-white group-hover:flex"><X size={12} /></button>
                </div>
              ))}
            </div>
          )}
          <div className="flex items-end gap-2">
          <button className="btn-ghost px-2" onClick={() => fileRef.current?.click()} title="Attach files or images (you can also paste images)" disabled={uploading}>{uploading ? <Spinner /> : <Paperclip size={16} />}</button>
          <input ref={fileRef} type="file" multiple hidden onChange={(e) => { void attach(e.target.files); e.target.value = ""; }} />
          <textarea ref={ta} rows={1} value={text} placeholder={running ? "Steer the run… (Esc to stop)" : "Message the team… use @name to address a teammate"}
            className="max-h-[260px] min-h-[38px] flex-1 resize-none bg-transparent px-1 py-2 text-[14px] leading-relaxed placeholder:text-faint focus:outline-none"
            onChange={(e) => onChange(e.target.value, e.target.selectionStart)}
            onKeyDown={(e) => {
              if (mention && matches.length && (e.key === "Enter" || e.key === "Tab")) { e.preventDefault(); pick(matches[0]); return; }
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void submit(); }
            }} />
          <button onClick={() => void submit()} disabled={!text.trim() && !images.length} className={clsx("btn h-9 w-9 shrink-0 p-0 text-white", running ? "bg-warn" : "bg-gradient-to-br from-brand to-accent")} title={running ? "Steer" : "Send"}>
            <ArrowUp size={17} />
          </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Welcome({ onStart }: { onStart: (text: string, agent?: string) => Promise<void> }) {
  const store = useStore();
  return (
    <div className="flex flex-1 items-center justify-center overflow-y-auto p-8">
      <div className="w-full max-w-2xl space-y-8">
        <div className="flex flex-col items-center gap-3 text-center">
          <LogoFull width={260} />
          <h1 className="text-2xl font-semibold">Your human + agent team for <span className="wordmark">{store.current?.name}</span></h1>
          <p className="max-w-lg text-[14px] text-muted">The Lead talks with you and routes the work: the Planner breaks it down, the Researcher digs, Builders build, the Tester validates, the Reviewer judges and the Troubleshooter unblocks. Teammates on this workspace see the same chats, board and goals.</p>
        </div>
        <div className="flex flex-wrap justify-center gap-2">
          {store.agents.filter((a) => a.enabled).map((a) => (
            <button key={a.id} onClick={() => onStart("", a.id)} className="card flex items-center gap-2 px-3 py-2 text-[13px] hover:border-faint" title={`Chat with ${a.name}`}>
              <AgentAvatar agent={a} size={22} /><span style={{ color: a.color }}>{a.name}</span>
            </button>
          ))}
        </div>
        <div className="space-y-2">
          {EXAMPLES.map((e) => (
            <button key={e} onClick={() => onStart(e).catch(() => toast("Could not start a chat", "bad"))} className="card block w-full px-4 py-3 text-left text-[13.5px] text-muted hover:border-faint hover:text-ink">{e}</button>
          ))}
        </div>
      </div>
    </div>
  );
}
