import { KeyRound } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApprovalDock } from "./components/ApprovalDock";
import { LogoFull, Sidebar } from "./components/Sidebar";
import { Toaster } from "./components/ui";
import { api, setToken, type Status } from "./lib/api";
import { go, VIEWS, type View } from "./lib/nav";
import { StoreProvider, useRefresh, useStore } from "./lib/store";
import { BoardView } from "./views/BoardView";
import { ChatView } from "./views/ChatView";
import { ExtensionsView } from "./views/ExtensionsView";
import { FilesView } from "./views/FilesView";
import { GoalsView } from "./views/GoalsView";
import { IdeasView } from "./views/IdeasView";
import { MemoryView } from "./views/MemoryView";
import { SettingsView } from "./views/SettingsView";
import { TeamView } from "./views/TeamView";
import { UsageView } from "./views/UsageView";

// Routes live in the hash: #/chat/<id>, #/board/<task>, #/team …
function parseHash(): { view: View; sub: string | null } {
  const [, view = "chat", sub = null] = location.hash.replace(/^#/, "").split("/");
  return { view: (VIEWS.includes(view as View) ? view : "chat") as View, sub };
}

function initialTheme(): "dark" | "light" {
  try {
    const t = localStorage.getItem("stage1.theme");
    if (t === "dark" || t === "light") return t;
  } catch { /* storage unavailable */ }
  return matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function Shell() {
  const store = useStore();
  const [route, setRoute] = useState(parseHash);
  const [status, setStatus] = useState<Status | null>(null);
  const [theme, setTheme] = useState(initialTheme);
  const [badges, setBadges] = useState<Partial<Record<View, number>>>({});

  useEffect(() => {
    const on = () => setRoute(parseHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("stage1.theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);

  const refreshStatus = useCallback(() => {
    if (store.project) api.status(store.project).then(setStatus).catch(() => undefined);
  }, [store.project]);
  useEffect(() => {
    refreshStatus();
    const t = setInterval(refreshStatus, 15000);
    return () => clearInterval(t);
  }, [refreshStatus]);

  useRefresh(["tasks", "goals", "ideas"], () => {
    Promise.all([api.ideas(store.project), api.goals(store.project), api.tasks(store.project)]).then(([ideas, goals, tasks]) =>
      setBadges({
        ideas: ideas.filter((i) => i.status === "new").length,
        goals: goals.filter((g) => g.status === "paused" && g.question).length,
        board: tasks.filter((t) => t.status === "blocked" || t.status === "proposed").length,
      })).catch(() => undefined);
  });

  // chat: default to the most recent conversation of this project
  useEffect(() => {
    if (route.view !== "chat" || route.sub) return;
    const first = store.sessions.find((s) => s.kind === "chat");
    if (first) go("chat", first.id);
  }, [route, store.sessions]);

  const newChat = async (agent?: string) => go("chat", await store.newSession(agent));
  const discuss = async (text: string) => { store.setDraft(text); await newChat(); };

  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar view={route.view} setView={(v) => go(v, v === "chat" ? store.sessions.find((s) => s.kind === "chat")?.id : null)}
        active={route.view === "chat" ? route.sub : null} onOpen={(sid) => go("chat", sid)} onNew={() => void newChat()}
        theme={theme} toggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))} badges={badges} />
      <main className="flex min-w-0 flex-1" key={store.project}>
        {route.view === "chat" && <ChatView key={route.sub ?? "none"} sid={route.sub} onNew={newChat} />}
        {route.view === "team" && <TeamView onOpenSession={(sid) => go("chat", sid)} onNewChat={newChat} />}
        {route.view === "files" && <FilesView onDiscuss={discuss} />}
        {route.view === "board" && <BoardView taskId={route.sub} onOpenSession={(sid) => go("chat", sid)} />}
        {route.view === "goals" && <GoalsView onOpenSession={(sid) => go("chat", sid)} />}
        {route.view === "ideas" && <IdeasView onDiscuss={discuss} />}
        {route.view === "memory" && <MemoryView />}
        {route.view === "usage" && <UsageView />}
        {route.view === "extensions" && <ExtensionsView />}
        {route.view === "settings" && <SettingsView status={status} refreshStatus={refreshStatus} />}
      </main>
      <ApprovalDock />
      <Toaster />
    </div>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [token, setTok] = useState("");
  const [err, setErr] = useState("");
  const submit = async () => {
    setToken(token.trim());
    const r = await api.authCheck().catch(() => null);
    if (r?.ok) onDone();
    else { setToken(null); setErr("That token was not accepted."); }
  };
  return (
    <div className="flex h-dvh items-center justify-center p-4">
      <div className="card w-full max-w-sm space-y-4 p-6">
        <LogoFull width={240} />
        <div className="text-center text-[10.5px] font-medium uppercase tracking-[0.24em] text-faint">by SIOPS</div>
        <p className="text-[13px] text-muted">Sign in with your member token (an admin creates it under Settings → Members), or the admin token printed at startup.</p>
        <input className="input font-mono" type="password" autoFocus value={token} onChange={(e) => setTok(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} placeholder="s1m_…" />
        {err && <p className="text-[12.5px] text-bad">{err}</p>}
        <button className="btn-primary w-full" onClick={submit}><KeyRound size={14} /> Sign in</button>
      </div>
    </div>
  );
}

export default function App() {
  const [auth, setAuth] = useState<"checking" | "ok" | "login">("checking");
  useEffect(() => {
    api.authCheck().then((r) => setAuth(!r.required || r.ok ? "ok" : "login")).catch(() => setAuth("login"));
    const on = () => setAuth("login");
    window.addEventListener("stage1:unauthorized", on);
    return () => window.removeEventListener("stage1:unauthorized", on);
  }, []);
  if (auth === "checking") return null;
  if (auth === "login") return <Login onDone={() => setAuth("ok")} />;
  return <StoreProvider><Shell /></StoreProvider>;
}
