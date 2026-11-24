import clsx from "clsx";
import {
  Brain, ChevronRight, ExternalLink, FilePen, FilePlus2, FileText, FolderTree, Globe, ListChecks, ListPlus, NotebookPen, Plug,
  Search, Sparkles, SquareTerminal, Users, Wrench, type LucideIcon,
} from "lucide-react";
import { useState } from "react";
import { useStore } from "../lib/store";
import { AgentAvatar, Markdown, Spinner } from "./ui";

const ICONS: Record<string, LucideIcon> = {
  read_file: FileText, write_file: FilePlus2, edit_file: FilePen, list_files: FolderTree, grep: Search, bash: SquareTerminal,
  memory_add: Brain, memory_search: Brain, todo_write: ListChecks, load_skill: Sparkles, read_skill_file: Sparkles,
  run_skill_script: Sparkles, canvas_write: NotebookPen, canvas_read: NotebookPen, canvas_list: NotebookPen, web_fetch: Globe,
  create_task: ListPlus, list_team: Users,
};

export function parseArgs(args: string): Record<string, unknown> {
  try { const v = JSON.parse(args || "{}"); return v && typeof v === "object" ? v : {}; } catch { return {}; }
}

function headline(name: string, a: Record<string, unknown>): string {
  const s = (k: string) => (typeof a[k] === "string" ? (a[k] as string) : "");
  switch (name) {
    case "bash": return s("command");
    case "read_file": case "write_file": case "edit_file": return s("path");
    case "list_files": return `${s("path") || "."}${s("pattern") ? ` · ${s("pattern")}` : ""}`;
    case "grep": return `/${s("pattern")}/${s("path") ? ` in ${s("path")}` : ""}`;
    case "memory_add": return s("text");
    case "memory_search": return s("query");
    case "todo_write": return `${Array.isArray(a.todos) ? a.todos.length : 0} items`;
    case "canvas_write": return s("title") || s("id");
    case "web_fetch": return s("url");
    case "create_task": return s("title");
    case "load_skill": return s("name");
    default: return (Object.values(a).find((v) => typeof v === "string") as string | undefined) ?? "";
  }
}

export function ToolCard({ id, name, arguments: args, result, onOpenSession }: {
  id: string; name: string; arguments: string; result: string | null; onOpenSession?: (sid: string) => void;
}) {
  if (name === "delegate") return <DelegateCard id={id} args={args} result={result} onOpenSession={onOpenSession} />;
  return <PlainToolCard name={name} args={args} result={result} />;
}

function PlainToolCard({ name, args, result }: { name: string; args: string; result: string | null }) {
  const [open, setOpen] = useState(false);
  const a = parseArgs(args);
  const running = result === null;
  const failed = !!result && result.startsWith("ERROR");
  const exit = result?.match(/^\[exit (-?\d+)\]/)?.[1];
  const Icon = name.startsWith("mcp__") ? Plug : ICONS[name] ?? Wrench;
  const label = name.startsWith("mcp__") ? name.split("__").slice(1).join(" · ") : name;
  return (
    <div className={clsx("overflow-hidden rounded-lg border bg-panel transition animate-rise", running ? "border-brand/40 shadow-glow" : failed ? "border-bad/35" : "border-line")}>
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2.5 px-3 py-1.5 text-left">
        <ChevronRight size={13} className={clsx("shrink-0 text-faint transition", open && "rotate-90")} />
        <Icon size={14} className={clsx("shrink-0", running ? "text-brand" : failed ? "text-bad" : "text-muted")} />
        <span className="shrink-0 font-mono text-[12px] font-medium">{label}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-muted">{headline(name, a)}</span>
        {running && <Spinner className="text-brand" />}
        {exit !== undefined && <span className={clsx("chip font-mono", exit === "0" ? "border-ok/30 bg-ok/10 text-ok" : "border-bad/30 bg-bad/10 text-bad")}>exit {exit}</span>}
        {failed && exit === undefined && <span className="chip border-bad/30 bg-bad/10 text-bad">{result!.startsWith("ERROR: blocked") ? "blocked" : "error"}</span>}
      </button>
      {open && (
        <div className="space-y-2 border-t border-line bg-bg/60 px-3 py-2.5">
          {Object.keys(a).length > 0 && (
            <div>
              <div className="label">arguments</div>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-muted">
                {name === "bash" ? String(a.command ?? "") : JSON.stringify(a, null, 2)}
              </pre>
            </div>
          )}
          <div>
            <div className="label">{running ? "running…" : "result"}</div>
            <pre className={clsx("max-h-96 overflow-auto whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed", failed ? "text-bad" : "text-ink/85")}>
              {running ? "" : result?.replace(/^\[exit -?\d+\]\n?/, "") || "(no output)"}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}

/** A delegation shows the teammate working live: current tool, streaming text, then its report. */
function DelegateCard({ id, args, result, onOpenSession }: { id: string; args: string; result: string | null; onOpenSession?: (sid: string) => void }) {
  const store = useStore();
  const a = parseArgs(args);
  const target = store.agents.find((x) => x.id === a.agent || x.name.toLowerCase() === String(a.agent ?? "").toLowerCase());
  const subId = store.callToSub[id] ?? result?.match(/transcript (s_[a-f0-9]+)/)?.[1];
  const sub = subId ? store.subs[subId] : undefined;
  const running = result === null;
  const failed = !!result && result.startsWith("ERROR");
  const [open, setOpen] = useState(false);
  const report = result?.replace(/^\[.*? reports — transcript s_[a-f0-9]+\]\n?/, "") ?? "";
  const preview = (sub?.stream.text || "").slice(-280);
  return (
    <div className={clsx("overflow-hidden rounded-xl border bg-panel animate-rise", running ? "shadow-glow" : failed ? "border-bad/35" : "border-line")}
      style={running && target ? { borderColor: `${target.color}66` } : undefined}>
      <div className="flex items-center gap-2.5 px-3 py-2">
        <AgentAvatar agent={target} size={24} pulse={running} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-[13px]">
            <span className="text-faint">delegated to</span>
            <span className="font-semibold" style={{ color: target?.color }}>{target?.name ?? String(a.agent)}</span>
            {running && <span className="chip border-line text-muted">{sub?.tool ? <>using <span className="font-mono">{sub.tool}</span></> : "thinking"}<Spinner className="ml-1" /></span>}
            {!running && !failed && <span className="chip border-ok/30 bg-ok/10 text-ok">reported</span>}
            {failed && <span className="chip border-bad/30 bg-bad/10 text-bad">error</span>}
            {sub && sub.steps > 0 && <span className="text-[11px] text-faint">{sub.steps} step{sub.steps > 1 ? "s" : ""}</span>}
          </div>
          <div className="truncate text-[12px] text-muted">{String(a.task ?? "")}</div>
        </div>
        {subId && onOpenSession && (
          <button onClick={() => onOpenSession(subId)} className="btn-ghost px-2 py-1 text-[12px]" title="Open the teammate's transcript">
            <ExternalLink size={13} /> transcript
          </button>
        )}
        {!running && <button onClick={() => setOpen((o) => !o)} className="btn-ghost px-1.5 py-1"><ChevronRight size={14} className={clsx("transition", open && "rotate-90")} /></button>}
      </div>
      {running && preview && <div className="border-t border-line bg-bg/50 px-3 py-2 font-mono text-[11.5px] leading-relaxed text-muted">…{preview}</div>}
      {!running && open && <div className="border-t border-line bg-bg/40 px-4 py-2"><Markdown>{report || "(no report)"}</Markdown></div>}
    </div>
  );
}
