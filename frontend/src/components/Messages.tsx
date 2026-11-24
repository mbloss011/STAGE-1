import clsx from "clsx";
import { AlertTriangle, ChevronRight, CornerDownRight, Cpu, Layers } from "lucide-react";
import { Fragment, useState } from "react";
import { api, type Message } from "../lib/api";
import { useStore, type Stream } from "../lib/store";
import { ToolCard } from "./ToolCard";
import { AgentAvatar, Markdown, MemberAvatar, Spinner } from "./ui";

function Thinking({ text, live }: { text: string; live?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!text.trim()) return null;
  return (
    <div className="text-[12.5px]">
      <button onClick={() => setOpen((o) => !o)} className="flex items-center gap-1 text-faint hover:text-muted">
        <ChevronRight size={12} className={clsx("transition", open && "rotate-90")} />
        {live ? <>thinking <Spinner /></> : "thought process"}
      </button>
      {(open || live) && (
        <div className={clsx("mt-1 whitespace-pre-wrap border-l-2 border-line pl-3 leading-relaxed text-muted", live && !open && "line-clamp-3")}>
          {live && !open ? text.slice(-400) : text}
        </div>
      )}
    </div>
  );
}

function AgentHeader({ agentId }: { agentId?: string }) {
  const { agentMap } = useStore();
  const a = agentId ? agentMap[agentId] : undefined;
  return (
    <div className="mb-1.5 flex items-center gap-2">
      <AgentAvatar agent={a} size={22} />
      <span className="text-[13px] font-semibold" style={{ color: a?.color }}>{a?.name ?? agentId ?? "agent"}</span>
      {a && <span className="text-[11px] text-faint">{a.role}</span>}
    </div>
  );
}

export function Messages({ messages, stream, running, runningAgent, onOpenSession }: {
  messages: Message[]; stream: Stream; running: boolean; runningAgent?: string; onOpenSession?: (sid: string) => void;
}) {
  const store = useStore();
  const { agentMap } = store;
  const results: Record<string, string> = {};
  for (const m of messages) if (m.role === "tool" && m.tool_call_id) results[m.tool_call_id] = m.content;
  let lastAgent: string | undefined;
  return (
    <div className="space-y-4">
      {messages.map((m, i) => {
        if (m.role === "tool") return null;
        if (m.role === "summary") {
          lastAgent = undefined;
          return (
            <div key={i} className="flex items-center gap-3 text-[11.5px] text-faint">
              <div className="h-px flex-1 bg-line" /><Layers size={12} /> earlier context summarized to save room<div className="h-px flex-1 bg-line" />
            </div>
          );
        }
        if (m.role === "user") {
          lastAgent = undefined;
          if (m.from && m.from !== "user") {
            const from = m.from === "orchestrator" ? null : agentMap[m.from];
            return (
              <div key={i} className="rounded-xl border border-dashed border-line bg-raised/40 px-4 py-3">
                <div className="mb-1 flex items-center gap-2 text-[12px] text-faint">
                  {from ? <AgentAvatar agent={from} size={18} /> : <Cpu size={14} />}
                  <span className="font-medium text-muted">{from?.name ?? "Orchestrator"}</span>
                  <CornerDownRight size={12} /> brief
                </div>
                <div className="max-h-72 overflow-y-auto text-[13px]"><Markdown>{m.content}</Markdown></div>
              </div>
            );
          }
          const mine = !m.by || m.by === store.me?.id;
          const author = m.by_name ? store.online.find((p) => p.member === m.by) : undefined;
          return (
            <div key={i} className={clsx("flex items-end gap-2", mine ? "justify-end" : "justify-start")}>
              {!mine && m.by_name && <MemberAvatar name={m.by_name} color={author?.color} size={24} />}
              <div className={clsx("max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md px-4 py-2.5 text-[14px] leading-relaxed",
                m.steer ? "border border-warn/40 bg-warn/10" : "bg-raised")}>
                {m.by_name && !mine && <div className="mb-0.5 text-[11px] font-semibold text-muted">{m.by_name}</div>}
                {m.steer && <div className="mb-0.5 text-[10.5px] font-medium uppercase tracking-wide text-warn">steering{m.by_name ? ` · ${m.by_name}` : ""}</div>}
                {m.images && m.images.length > 0 && (
                  <div className={clsx("flex flex-wrap justify-end gap-2", m.content && "mb-2")}>
                    {m.images.map((p) => (
                      <a key={p} href={api.rawUrl(store.project, p)} target="_blank" rel="noreferrer" title={p}>
                        <img src={api.rawUrl(store.project, p)} alt={p} className="max-h-48 max-w-[16rem] rounded-lg border border-line object-contain" />
                      </a>
                    ))}
                  </div>
                )}
                {m.content}
              </div>
            </div>
          );
        }
        // assistant
        const showHeader = m.agent !== lastAgent;
        lastAgent = m.agent;
        return (
          <div key={i} className="animate-rise">
            {showHeader && <AgentHeader agentId={m.agent} />}
            <div className="space-y-2 pl-[30px]">
              {m.reasoning && <Thinking text={m.reasoning} />}
              {m.content && <Markdown>{m.content}</Markdown>}
              {m.interrupted && <div className="text-[12px] text-faint">(interrupted)</div>}
              {m.error && (
                <div className="flex items-start gap-2 rounded-lg border border-bad/30 bg-bad/10 px-3 py-2 text-[13px] text-bad">
                  <AlertTriangle size={14} className="mt-0.5 shrink-0" /><span className="whitespace-pre-wrap break-words">{m.error}</span>
                </div>
              )}
              {m.tool_calls && m.tool_calls.length > 0 && (
                <div className="space-y-1.5">
                  {m.tool_calls.map((c) => (
                    <Fragment key={c.id}>
                      <ToolCard id={c.id} name={c.name} arguments={c.arguments} result={results[c.id] ?? (running ? null : "ERROR: interrupted")} onOpenSession={onOpenSession} />
                    </Fragment>
                  ))}
                </div>
              )}
            </div>
          </div>
        );
      })}
      {running && (
        <div className="animate-rise">
          {runningAgent !== lastAgent && <AgentHeader agentId={runningAgent} />}
          <div className="space-y-2 pl-[30px]">
            {stream.reasoning && <Thinking text={stream.reasoning} live={!stream.text} />}
            {stream.text ? <Markdown>{stream.text}</Markdown> : !stream.reasoning && <Spinner className="text-brand" />}
          </div>
        </div>
      )}
    </div>
  );
}
