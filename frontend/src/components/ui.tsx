import clsx from "clsx";
import {
  Bot, Box, Brain, Clapperboard, Code2, Crown, Film, FlaskConical, Mic, Hammer, LifeBuoy, Map, Palette, PenTool, Rocket, Search, ShieldCheck, Sparkles, TestTube2, User, X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Agent, Goal, TaskStatus } from "../lib/api";

export const AGENT_ICONS: Record<string, LucideIcon> = {
  crown: Crown, map: Map, hammer: Hammer, search: Search, "shield-check": ShieldCheck, "life-buoy": LifeBuoy, bot: Bot,
  code: Code2, palette: Palette, pen: PenTool, rocket: Rocket, test: TestTube2, brain: Brain, sparkles: Sparkles,
  clapperboard: Clapperboard, film: Film, box: Box, mic: Mic, "flask-conical": FlaskConical,
};

export function AgentAvatar({ agent, size = 22, pulse, className }: { agent?: Agent | null; size?: number; pulse?: boolean; className?: string }) {
  const Icon = agent ? AGENT_ICONS[agent.icon] ?? Bot : User;
  const color = agent?.color ?? "rgb(var(--muted))";
  return (
    <span className={clsx("relative inline-flex shrink-0 items-center justify-center rounded-lg", className)}
      style={{ width: size, height: size, background: `${color}22`, color, boxShadow: `inset 0 0 0 1px ${color}55` }}>
      {pulse && <span className="absolute inset-0 animate-ping rounded-lg" style={{ background: `${color}33` }} />}
      <Icon size={Math.round(size * 0.58)} />
    </span>
  );
}

/** A human on the workspace: initials on their colour. */
export function MemberAvatar({ name, color, size = 22, title, ring }: { name: string; color?: string; size?: number; title?: string; ring?: boolean }) {
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?";
  const c = color || "#38bdf8";
  return (
    <span title={title ?? name} className={clsx("inline-flex shrink-0 items-center justify-center rounded-full font-semibold", ring && "ring-2 ring-panel")}
      style={{ width: size, height: size, fontSize: Math.max(9, size * 0.42), background: `${c}2e`, color: c, boxShadow: `inset 0 0 0 1px ${c}66` }}>
      {initials}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <span className={clsx("inline-flex items-center gap-0.5", className)} aria-label="working">
      {[0, 1, 2].map((i) => <span key={i} className="h-1 w-1 animate-pulseDot rounded-full bg-current" style={{ animationDelay: `${i * 160}ms` }} />)}
    </span>
  );
}

export function Dot({ tone }: { tone: "ok" | "bad" | "warn" | "idle" | "live" }) {
  return (
    <span className="relative inline-flex h-2 w-2 shrink-0">
      {tone === "live" && <span className="absolute inset-0 animate-ping rounded-full bg-brand/60" />}
      <span className={clsx("relative h-2 w-2 rounded-full", { "bg-ok": tone === "ok", "bg-bad": tone === "bad", "bg-warn": tone === "warn", "bg-faint": tone === "idle", "bg-brand": tone === "live" })} />
    </span>
  );
}

export const TASK_TONE: Record<TaskStatus, string> = {
  proposed: "border-violet/40 bg-violet/10 text-violet",
  pending: "border-warn/40 bg-warn/10 text-warn",
  researching: "border-accent/50 bg-accent/10 text-accent",
  testing: "border-teal-400/50 bg-teal-400/10 text-teal-400",
  active: "border-brand/50 bg-brand/10 text-brand",
  evaluating: "border-info/50 bg-info/10 text-info",
  troubleshooting: "border-bad/50 bg-bad/10 text-bad",
  done: "border-ok/40 bg-ok/10 text-ok",
  failed: "border-bad/40 bg-bad/10 text-bad",
  blocked: "border-warn/60 bg-warn/15 text-warn",
  cancelled: "border-line bg-raised text-faint",
};
const TASK_LABEL: Partial<Record<TaskStatus, string>> = { pending: "queued", researching: "researching", active: "building", testing: "testing", evaluating: "reviewing" };

export function TaskBadge({ status }: { status: TaskStatus }) {
  const live = ["researching", "active", "testing", "evaluating", "troubleshooting"].includes(status);
  return (
    <span className={clsx("chip", TASK_TONE[status])}>
      {live && <span className="h-1.5 w-1.5 animate-pulseDot rounded-full bg-current" />}
      {TASK_LABEL[status] ?? status}
    </span>
  );
}

const GOAL_TONE: Record<Goal["status"], string> = {
  active: "border-brand/50 bg-brand/10 text-brand", paused: "border-warn/40 bg-warn/10 text-warn",
  achieved: "border-ok/40 bg-ok/10 text-ok", archived: "border-line bg-raised text-faint",
};
export function GoalBadge({ status }: { status: Goal["status"] }) {
  return <span className={clsx("chip", GOAL_TONE[status])}>{status}</span>;
}

export function Progress({ value, className }: { value: number; className?: string }) {
  return (
    <div className={clsx("h-1.5 overflow-hidden rounded-full bg-raised", className)}>
      <div className="h-full rounded-full bg-gradient-to-r from-brand to-accent transition-all duration-500" style={{ width: `${Math.max(2, Math.min(100, value))}%` }} />
    </div>
  );
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/50 p-4 pt-[7vh] backdrop-blur-[2px]" onMouseDown={onClose}>
      <div onMouseDown={(e) => e.stopPropagation()} className={clsx("card w-full animate-rise", wide ? "max-w-3xl" : "max-w-lg")} role="dialog">
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <div className="text-[15px] font-semibold">{title}</div>
          <button onClick={onClose} className="btn-ghost px-1.5" aria-label="close"><X size={16} /></button>
        </div>
        <div className="max-h-[70vh] space-y-4 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({ open, onClose, title, children, actions }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; actions?: ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-40 flex justify-end bg-black/30" onMouseDown={onClose}>
      <div onMouseDown={(e) => e.stopPropagation()} className="flex h-full w-full max-w-2xl animate-rise flex-col border-l border-line bg-panel shadow-card">
        <div className="flex min-h-14 items-center gap-3 border-b border-line px-5 py-2">
          <div className="min-w-0 flex-1 text-[15px] font-semibold">{title}</div>
          {actions}
          <button onClick={onClose} className="btn-ghost px-1.5" aria-label="close"><X size={16} /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
      </div>
    </div>,
    document.body,
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[12px] text-faint">{hint}</span>}
    </label>
  );
}

export function Toggle({ on, onChange, disabled, label }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className={clsx("relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition disabled:opacity-40", on ? "border-brand/60 bg-brand/80" : "border-line bg-raised")}>
      <span className={clsx("inline-block h-3.5 w-3.5 rounded-full bg-white shadow transition", on ? "translate-x-[18px]" : "translate-x-[3px]")} />
    </button>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, className }: { tabs: { id: T; label: ReactNode; badge?: number }[]; value: T; onChange: (t: T) => void; className?: string }) {
  return (
    <div className={clsx("flex gap-1 border-b border-line", className)}>
      {tabs.map((t) => (
        <button key={t.id} onClick={() => onChange(t.id)}
          className={clsx("-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm transition", value === t.id ? "border-brand text-ink" : "border-transparent text-muted hover:text-ink")}>
          {t.label}
          {!!t.badge && <span className="rounded-full bg-brand/15 px-1.5 text-[10px] font-semibold text-brand">{t.badge}</span>}
        </button>
      ))}
    </div>
  );
}

export function Empty({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-2 py-16 text-center">
      <span className="rounded-2xl border border-line bg-raised p-3 text-faint"><Icon size={22} /></span>
      <div className="text-[15px] font-medium">{title}</div>
      {children && <div className="text-[13px] text-muted">{children}</div>}
    </div>
  );
}

export function Markdown({ children }: { children: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ node: _n, ...p }) => <a {...p} target="_blank" rel="noreferrer" /> }}>{children}</ReactMarkdown>
    </div>
  );
}

// ───────────────────────────────────────────── toasts
type Toast = { id: number; text: string; tone: "ok" | "bad" };
let pushToast: (t: Omit<Toast, "id">) => void = () => undefined;
export function toast(text: string, tone: "ok" | "bad" = "ok") { pushToast({ text, tone }); }

export function Toaster() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(() => {
    pushToast = (t) => {
      const id = Date.now() + Math.random();
      setItems((xs) => [...xs, { ...t, id }]);
      window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), t.tone === "bad" ? 6000 : 3000);
    };
  }, []);
  return createPortal(
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex flex-col gap-2">
      {items.map((t) => (
        <div key={t.id} className={clsx("card pointer-events-auto max-w-sm animate-rise px-4 py-2.5 text-[13px]", t.tone === "bad" ? "border-bad/40 text-bad" : "text-ink")}>{t.text}</div>
      ))}
    </div>,
    document.body,
  );
}

/** Run an action, toast the outcome, return whether it succeeded. */
export async function act<T>(fn: () => Promise<T>, ok?: string): Promise<T | undefined> {
  try {
    const r = await fn();
    if (ok) toast(ok);
    return r;
  } catch (e) {
    toast((e as Error).message || "Something went wrong", "bad");
    return undefined;
  }
}

export function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)}d ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

export function fmtTokens(n: number): string {
  if (n >= 1e6) return `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k`;
  return String(n);
}

export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = window.setInterval(() => setNow(Date.now()), intervalMs); return () => window.clearInterval(t); }, [intervalMs]);
  return now;
}
