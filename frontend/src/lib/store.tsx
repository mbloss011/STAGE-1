import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type ActivityEvent, type Agent, type LiveRun, type Message, type Presence, type Principal, type Project, type Session } from "./api";
import { live, type LiveEvent } from "./socket";
import { toast } from "../components/ui";

export type Stream = { text: string; reasoning: string };
export type Chat = { messages: Message[]; running: boolean; stream: Stream; plan: Session["plan"]; session?: Session };
export type Sub = { session: string; agent: string; parent: string; call: string; stream: Stream; tool: string; status: "running" | "done" | "error"; final: string; steps: number };
export type Area = "tasks" | "goals" | "ideas" | "files" | "canvas" | "memory" | "agents" | "skills" | "mcp" | "settings" | "sessions" | "projects" | "members";

type Store = {
  connected: boolean;
  me: Principal | null; workspace: string; online: Presence[]; canAdmin: boolean; canWork: boolean;
  setViewing: (session: string | null) => void;
  projects: Project[]; project: string; current: Project | undefined; setProject: (id: string) => void; refreshProjects: () => Promise<void>;
  agents: Agent[]; agentMap: Record<string, Agent>; refreshAgents: () => Promise<void>;
  sessions: Session[]; refreshSessions: () => Promise<void>; newSession: (agent?: string) => Promise<string>; remove: (sid: string) => Promise<void>;
  chats: Record<string, Chat>; loadChat: (sid: string) => Promise<void>; send: (sid: string, text: string, images?: string[]) => Promise<void>; stop: (sid: string) => Promise<void>;
  subs: Record<string, Sub>; callToSub: Record<string, string>;
  live: Record<string, LiveRun>;
  activity: ActivityEvent[];
  ticks: Partial<Record<Area, number>>;
  draft: string; setDraft: (s: string) => void;
};

const Ctx = createContext<Store | null>(null);
const EMPTY: Stream = { text: "", reasoning: "" };
const TICK_FOR: Record<string, Area> = {
  "task.created": "tasks", "task.transition": "tasks", "task.verify": "tasks", "goal.created": "goals", "goal.planning": "goals",
  "goal.planned": "goals", "ideas.new": "ideas", "idea.promoted": "ideas", canvas: "canvas", "file.changed": "files",
};

function loadProjectId(): string {
  try { return localStorage.getItem("aistack.project") ?? ""; } catch { return ""; }
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProjectId] = useState(loadProjectId);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [chats, setChats] = useState<Record<string, Chat>>({});
  const [subs, setSubs] = useState<Record<string, Sub>>({});
  const [callToSub, setCallToSub] = useState<Record<string, string>>({});
  const [liveRuns, setLive] = useState<Record<string, LiveRun>>({});
  const [activity, setActivity] = useState<ActivityEvent[]>([]);
  const [ticks, setTicks] = useState<Partial<Record<Area, number>>>({});
  const [draft, setDraft] = useState("");
  const [me, setMe] = useState<Principal | null>(null);
  const [workspace, setWorkspace] = useState("");
  const [online, setOnline] = useState<Presence[]>([]);
  const viewing = useRef<string | null>(null);
  const projectRef = useRef(project);
  projectRef.current = project;

  const bump = useCallback((a: Area) => setTicks((t) => ({ ...t, [a]: (t[a] ?? 0) + 1 })), []);

  const refreshProjects = useCallback(async () => {
    const ps = await api.projects();
    setProjects(ps);
    setProjectId((cur) => (ps.some((p) => p.id === cur) ? cur : (ps.find((p) => p.default) ?? ps[0])?.id ?? ""));
  }, []);
  const refreshAgents = useCallback(async () => setAgents(await api.agents()), []);
  const refreshSessions = useCallback(async () => {
    if (projectRef.current) setSessions(await api.sessions(projectRef.current));
  }, []);

  const setProject = useCallback((id: string) => {
    setProjectId(id);
    try { localStorage.setItem("aistack.project", id); } catch { /* storage unavailable */ }
  }, []);

  const refreshMe = useCallback(async () => {
    const r = await api.me().catch(() => null);
    if (r) { setMe(r.member); setWorkspace(r.workspace.name); }
  }, []);
  const setViewing = useCallback((session: string | null) => {
    viewing.current = session;
    live.send({ type: "view", project: projectRef.current, session: session ?? "" });
  }, []);
  useEffect(() => { void refreshProjects(); void refreshAgents(); void refreshMe(); }, [refreshProjects, refreshAgents, refreshMe]);
  useEffect(() => { live.send({ type: "view", project, session: viewing.current ?? "" }); }, [project]);
  useEffect(() => {
    if (!project) return;
    void refreshSessions();
    api.events(project).then(setActivity).catch(() => undefined);
  }, [project, refreshSessions]);

  // ───────────────────────────────────────────── live events
  const throttle = useRef<number | undefined>();
  useEffect(() => {
    live.connect();
    const offStatus = live.onStatus((up) => {
      setConnected(up);
      if (up) {
        void refreshSessions(); void refreshAgents();
        live.send({ type: "view", project: projectRef.current, session: viewing.current ?? "" });
      }
    });
    const off = live.on((ev: LiveEvent) => {
      const d = ev.data ?? {};
      const sid: string | undefined = d.session;
      const patchChat = (id: string, f: (c: Chat) => Chat) =>
        setChats((cs) => (cs[id] ? { ...cs, [id]: f(cs[id]) } : cs));
      const patchSub = (id: string, f: (s: Sub) => Sub) =>
        setSubs((ss) => (ss[id] ? { ...ss, [id]: f(ss[id]) } : ss));

      switch (ev.type) {
        case "hello":
          setLive(Object.fromEntries((d.live as LiveRun[]).map((r) => [r.session, r])));
          if (d.me) setMe(d.me);
          if (d.online) setOnline(d.online);
          break;
        case "presence":
          setOnline(d.online ?? []);
          break;
        case "run.start":
          setLive((l) => ({ ...l, [sid!]: { session: sid!, agent: d.agent, project: ev.project ?? "", title: d.title, kind: d.kind, tool: "", started: ev.ts, depth: d.depth ?? 0, parent: d.parent ?? "" } }));
          patchChat(sid!, (c) => ({ ...c, running: true, stream: EMPTY }));
          if (d.parent) {
            setSubs((ss) => ({ ...ss, [sid!]: { session: sid!, agent: d.agent, parent: d.parent, call: d.call ?? "", stream: EMPTY, tool: "", status: "running", final: "", steps: 0 } }));
            if (d.call) setCallToSub((m) => ({ ...m, [d.call]: sid! }));
          }
          break;
        case "run.delta":
          patchChat(sid!, (c) => ({ ...c, stream: { ...c.stream, text: c.stream.text + d.text } }));
          patchSub(sid!, (s) => ({ ...s, stream: { ...s.stream, text: s.stream.text + d.text } }));
          break;
        case "run.reasoning":
          patchChat(sid!, (c) => ({ ...c, stream: { ...c.stream, reasoning: c.stream.reasoning + d.text } }));
          patchSub(sid!, (s) => ({ ...s, stream: { ...s.stream, reasoning: s.stream.reasoning + d.text } }));
          break;
        case "run.message":
          patchChat(sid!, (c) => ({ ...c, messages: [...c.messages, d.message], stream: EMPTY }));
          patchSub(sid!, (s) => ({ ...s, steps: s.steps + 1, stream: { text: d.message.content || s.stream.text, reasoning: "" } }));
          break;
        case "tool.start":
          setLive((l) => (l[sid!] ? { ...l, [sid!]: { ...l[sid!], tool: d.name } } : l));
          patchSub(sid!, (s) => ({ ...s, tool: d.name }));
          break;
        case "tool.end":
          setLive((l) => (l[sid!] ? { ...l, [sid!]: { ...l[sid!], tool: "" } } : l));
          patchChat(sid!, (c) => ({ ...c, messages: [...c.messages, d.message] }));
          patchSub(sid!, (s) => ({ ...s, tool: "" }));
          break;
        case "run.error":
          patchChat(sid!, (c) => ({ ...c, messages: [...c.messages, { role: "assistant", content: "", error: d.error, agent: d.agent }], stream: EMPTY }));
          patchSub(sid!, (s) => ({ ...s, status: "error", final: d.error }));
          break;
        case "tool.progress":
          setLive((l) => (l[sid!] ? { ...l, [sid!]: { ...l[sid!], tool: d.text } } : l));
          patchSub(sid!, (s) => ({ ...s, tool: d.text }));
          break;
        case "run.notice":
          toast(d.text, "bad");
          break;
        case "run.steered":
          patchChat(sid!, (c) => ({ ...c, messages: [...c.messages, { role: "user", content: d.text, steer: true, by: d.by, by_name: d.by_name }] }));
          break;
        case "run.end":
          setLive((l) => { const n = { ...l }; delete n[sid!]; return n; });
          patchChat(sid!, (c) => ({ ...c, running: false, stream: EMPTY }));
          patchSub(sid!, (s) => ({ ...s, status: s.status === "error" ? "error" : "done", final: d.final || s.stream.text, tool: "" }));
          window.clearTimeout(throttle.current);
          throttle.current = window.setTimeout(() => void refreshSessions(), 400);
          break;
        case "session.plan":
          patchChat(sid!, (c) => ({ ...c, plan: d.plan }));
          break;
        case "changed": {
          const what = d.what as Area;
          bump(what);
          if (what === "sessions") void refreshSessions();
          if (what === "agents") void refreshAgents();
          if (what === "projects") void refreshProjects();
          if (what === "settings") void refreshMe();
          break;
        }
      }
      if (TICK_FOR[ev.type]) bump(TICK_FOR[ev.type]);
      if (ev.id != null && (!ev.project || ev.project === projectRef.current)) {
        setActivity((a) => [ev, ...a].slice(0, 400));
      }
    });
    return () => { off(); offStatus(); };
  }, [bump, refreshAgents, refreshProjects, refreshSessions, refreshMe]);

  // ───────────────────────────────────────────── chat actions
  const loadChat = useCallback(async (sid: string) => {
    const r = await api.session(sid);
    setChats((cs) => ({ ...cs, [sid]: { messages: r.messages, running: r.running, stream: cs[sid]?.stream ?? EMPTY, plan: r.session.plan, session: r.session } }));
  }, []);

  const newSession = useCallback(async (agent?: string) => {
    const s = await api.newSession(projectRef.current, agent);
    setChats((cs) => ({ ...cs, [s.id]: { messages: [], running: false, stream: EMPTY, plan: [], session: s } }));
    setSessions((ss) => [s, ...ss]);
    return s.id;
  }, []);

  const send = useCallback(async (sid: string, text: string, images?: string[]) => {
    const running = !!chats[sid]?.running;
    const by = me && !me.synthetic ? { by: me.id, by_name: me.name } : {};
    if (!running) setChats((cs) => ({ ...cs, [sid]: { ...(cs[sid] ?? { messages: [], plan: [], stream: EMPTY }), running: true, messages: [...(cs[sid]?.messages ?? []), { role: "user", content: text, ts: Date.now() / 1000, images: images?.length ? images : undefined, ...by }] } }));
    try {
      await api.send(sid, text, images);
    } catch (e) {
      setChats((cs) => ({ ...cs, [sid]: { ...cs[sid], running: false, messages: [...cs[sid].messages, { role: "assistant", content: "", error: String((e as Error).message) }] } }));
    }
  }, [chats, me]);

  const stop = useCallback(async (sid: string) => { await api.stop(sid); }, []);
  const remove = useCallback(async (sid: string) => {
    await api.deleteSession(sid);
    setSessions((ss) => ss.filter((s) => s.id !== sid));
  }, []);

  const agentMap = useMemo(() => Object.fromEntries(agents.map((a) => [a.id, a])), [agents]);
  const rank = { viewer: 0, member: 1, admin: 2, owner: 3 }[me?.role ?? "owner"];
  const value: Store = {
    connected, me, workspace, online, canAdmin: rank >= 2, canWork: rank >= 1, setViewing, projects, project, current: projects.find((p) => p.id === project), setProject, refreshProjects,
    agents, agentMap, refreshAgents, sessions, refreshSessions, newSession, remove,
    chats, loadChat, send, stop, subs, callToSub, live: liveRuns, activity, ticks, draft, setDraft,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useStore(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("useStore outside provider");
  return s;
}

/** Re-run `fn` whenever one of the areas changes (and on mount / project switch). */
export function useRefresh(areas: Area[], fn: () => void) {
  const { ticks, project } = useStore();
  const key = areas.map((a) => ticks[a] ?? 0).join(":");
  useEffect(() => {
    if (project) fn();
  }, [key, project]); // eslint-disable-line react-hooks/exhaustive-deps
}
