import { BarChart3 } from "lucide-react";
import { useState } from "react";
import { AgentAvatar, Empty, fmtTokens } from "../components/ui";
import { api, type Usage, type UsageRow } from "../lib/api";
import { useRefresh, useStore } from "../lib/store";

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card p-4">
      <div className="label">{label}</div>
      <div className="text-2xl font-semibold tabular-nums">{value}</div>
      {sub && <div className="mt-0.5 text-[12px] text-muted">{sub}</div>}
    </div>
  );
}

/** Tokens per day: one series, one hue, rounded data-ends on the baseline, hover tooltip per bar. */
function DailyChart({ days }: { days: Usage["by_day"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 180, pad = 28;
  const max = Math.max(1, ...days.map((d) => d.prompt + d.completion));
  const bw = Math.max(4, Math.min(22, (W - pad) / Math.max(days.length, 1) - 4));
  const step = (W - pad) / Math.max(days.length, 1);
  const ticks = [0, 0.5, 1].map((f) => Math.round(max * f));
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H + 20}`} className="w-full" role="img" aria-label="Tokens per day">
        {ticks.map((t) => {
          const y = H - (t / max) * (H - 10);
          return <g key={t}><line x1={pad} x2={W} y1={y} y2={y} stroke="rgb(var(--line))" strokeWidth={1} strokeDasharray={t ? "2 4" : undefined} />
            <text x={pad - 6} y={y + 3} textAnchor="end" fontSize={10} fill="rgb(var(--faint))">{fmtTokens(t)}</text></g>;
        })}
        {days.map((d, i) => {
          const v = d.prompt + d.completion;
          const h = Math.max(1, (v / max) * (H - 10));
          const x = pad + i * step + (step - bw) / 2;
          return (
            <g key={d.day} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={pad + i * step} y={0} width={step} height={H} fill="transparent" />
              <path d={`M${x},${H} V${H - h + 4} q0,-4 4,-4 h${bw - 8} q4,0 4,4 V${H} Z`} fill="rgb(var(--brand))" opacity={hover === null || hover === i ? 1 : 0.45} />
              {(i === 0 || i === days.length - 1 || days.length <= 10) && (
                <text x={x + bw / 2} y={H + 14} textAnchor="middle" fontSize={10} fill="rgb(var(--faint))">{new Date(d.day * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hover !== null && days[hover] && (
        <div className="card pointer-events-none absolute top-0 px-3 py-2 text-[12px]" style={{ left: `${Math.min(80, ((pad + hover * step) / W) * 100)}%` }}>
          <div className="font-medium">{new Date(days[hover].day * 1000).toLocaleDateString()}</div>
          <div className="text-muted">{fmtTokens(days[hover].prompt)} in · {fmtTokens(days[hover].completion)} out · {days[hover].calls} calls</div>
        </div>
      )}
    </div>
  );
}

function Breakdown({ title, rows, agentColored }: { title: string; rows: UsageRow[]; agentColored?: boolean }) {
  const { agentMap } = useStore();
  const sorted = [...rows].sort((a, b) => b.prompt + b.completion - (a.prompt + a.completion));
  const max = Math.max(1, ...sorted.map((r) => r.prompt + r.completion));
  return (
    <div className="card p-4">
      <div className="mb-3 text-[13px] font-semibold">{title}</div>
      <table className="w-full text-[12.5px]">
        <thead><tr className="text-left text-[11px] uppercase tracking-wide text-faint"><th className="pb-2 font-medium">Name</th><th className="w-[40%] pb-2" /><th className="pb-2 text-right font-medium">In</th><th className="pb-2 text-right font-medium">Out</th><th className="pb-2 text-right font-medium">Calls</th></tr></thead>
        <tbody>
          {sorted.map((r) => {
            const a = agentColored ? agentMap[r.key] : undefined;
            return (
              <tr key={r.key} className="border-t border-line/60" title={`${r.key}: ${r.prompt.toLocaleString()} prompt + ${r.completion.toLocaleString()} completion tokens`}>
                <td className="py-1.5 pr-2"><span className="flex items-center gap-2">{agentColored && <AgentAvatar agent={a} size={18} />}<span className="truncate">{a?.name ?? r.key}</span></span></td>
                <td className="py-1.5 pr-3"><div className="h-2 rounded-full bg-raised"><div className="h-2 rounded-full" style={{ width: `${((r.prompt + r.completion) / max) * 100}%`, background: a?.color ?? "rgb(var(--brand))" }} /></div></td>
                <td className="py-1.5 text-right tabular-nums text-muted">{fmtTokens(r.prompt)}</td>
                <td className="py-1.5 text-right tabular-nums text-muted">{fmtTokens(r.completion)}</td>
                <td className="py-1.5 text-right tabular-nums text-muted">{r.calls}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function UsageView() {
  const store = useStore();
  const [days, setDays] = useState(30);
  const [scope, setScope] = useState<"project" | "all">("all");
  const [u, setU] = useState<Usage | null>(null);
  useRefresh(["tasks"], () => { api.usage(days, scope === "project" ? store.project : undefined).then(setU).catch(() => undefined); });
  const total = u ? u.by_day.reduce((s, d) => s + d.prompt + d.completion, 0) : 0;
  const calls = u ? u.by_day.reduce((s, d) => s + d.calls, 0) : 0;
  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="h-view">
        <h1 className="text-[15px] font-semibold">Usage</h1>
        <span className="text-[12.5px] text-faint">Token accounting per agent, model and provider.</span>
        <div className="flex-1" />
        <select className="input w-auto py-1" value={scope} onChange={(e) => { setScope(e.target.value as "project" | "all"); setU(null); api.usage(days, e.target.value === "project" ? store.project : undefined).then(setU); }}>
          <option value="all">All projects</option><option value="project">This project</option>
        </select>
        <select className="input w-auto py-1" value={days} onChange={(e) => { const d = Number(e.target.value); setDays(d); api.usage(d, scope === "project" ? store.project : undefined).then(setU); }}>
          {[1, 7, 30, 90].map((d) => <option key={d} value={d}>Last {d} day{d > 1 ? "s" : ""}</option>)}
        </select>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {!u ? null : calls === 0 ? <Empty icon={BarChart3} title="No model calls yet">Usage appears here as soon as an agent talks to a model.</Empty> : (
          <div className="mx-auto max-w-5xl space-y-4">
            <div className="grid gap-3 sm:grid-cols-4">
              <Tile label={`Tokens · ${days}d`} value={fmtTokens(total)} sub={`${calls.toLocaleString()} calls`} />
              <Tile label="Last 24h" value={fmtTokens(u.last_24h.prompt + u.last_24h.completion)} sub={`${u.last_24h.calls} calls`} />
              <Tile label="Busiest agent" value={store.agentMap[[...u.by_agent].sort((a, b) => b.prompt + b.completion - a.prompt - a.completion)[0]?.key]?.name ?? "—"} />
              <Tile label="Models used" value={String(u.by_model.length)} sub={`${u.by_provider.length} provider${u.by_provider.length === 1 ? "" : "s"}`} />
            </div>
            <div className="card p-4"><div className="mb-2 text-[13px] font-semibold">Tokens per day</div><DailyChart days={u.by_day} /></div>
            <div className="grid gap-4 lg:grid-cols-2">
              <Breakdown title="By agent" rows={u.by_agent} agentColored />
              <Breakdown title="By model" rows={u.by_model} />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
