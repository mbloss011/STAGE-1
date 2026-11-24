import { Check, ShieldAlert, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, type Approval } from "../lib/api";
import { live } from "../lib/socket";
import { useStore } from "../lib/store";

/** Risky tool calls wait here for a human. Stays hidden when nothing is pending. */
export function ApprovalDock() {
  const { agentMap, canWork } = useStore();
  const [items, setItems] = useState<Approval[]>([]);
  const refresh = useCallback(() => { api.approvals().then(setItems).catch(() => undefined); }, []);
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    const off = live.on((ev) => { if (ev.type === "approval.request" || ev.type === "approval.done") refresh(); });
    return () => { clearInterval(t); off(); };
  }, [refresh]);
  if (!items.length) return null;
  const decide = async (id: string, allow: boolean) => {
    setItems((x) => x.filter((a) => a.id !== id));
    await api.decideApproval(id, allow).catch(() => undefined);
    refresh();
  };
  return (
    <div className="fixed bottom-4 right-4 z-50 flex w-[420px] max-w-[calc(100vw-2rem)] flex-col gap-2">
      {items.map((a) => (
        <div key={a.id} className="card border-warn/50 p-3 shadow-lg">
          <div className="flex items-center gap-2 text-[13px] font-medium"><ShieldAlert size={15} className="text-warn" />
            {agentMap[a.agent]?.name ?? a.agent} wants to run <span className="font-mono">{a.tool}</span></div>
          {a.note && <p className="mt-1 text-[12px] text-muted">{a.note}</p>}
          <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-bg p-2 font-mono text-[11.5px]">{String(a.arguments.command ?? JSON.stringify(a.arguments, null, 2))}</pre>
          <div className="mt-2 flex justify-end gap-2">
            <button className="btn-ghost" disabled={!canWork} onClick={() => void decide(a.id, false)}><X size={14} /> Deny</button>
            <button className="btn-primary" disabled={!canWork} onClick={() => void decide(a.id, true)}><Check size={14} /> Approve</button>
          </div>
        </div>
      ))}
    </div>
  );
}
