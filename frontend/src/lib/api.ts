// Typed client for the STAGE-1 API.

export type Project = {
  id: string; name: string; path: string; description: string; instructions: string; color: string;
  archived: boolean; default: boolean; created: number; exists: boolean;
  counts: { tasks: number; goals: number; ideas: number };
};

export type AgentRole = "lead" | "planner" | "executor" | "researcher" | "tester" | "evaluator" | "troubleshooter" | "specialist";
export type Agent = {
  id: string; name: string; role: AgentRole; description: string; model: string; system_prompt: string;
  tools: string[]; color: string; icon: string; enabled: boolean; builtin: boolean; max_steps: number;
  temperature: number; max_concurrent: number; created: number;
};

export type Session = {
  id: string; project: string; title: string; kind: "chat" | "task" | "goal" | "sub"; agent: string; ref: string;
  parent: string; plan: { text: string; status: string }[]; created: number; updated: number; running?: boolean; created_by?: string;
};

export type ToolCallRef = { id: string; name: string; arguments: string };
export type Message = {
  _id?: number; role: "user" | "assistant" | "tool" | "summary"; content: string; agent?: string; from?: string;
  reasoning?: string; tool_calls?: ToolCallRef[] | null; tool_call_id?: string; name?: string; error?: string;
  steer?: boolean; interrupted?: boolean; ts?: number; images?: string[]; by?: string; by_name?: string;
};

export type TaskStatus = "proposed" | "pending" | "researching" | "active" | "testing" | "evaluating" | "troubleshooting" | "done" | "failed" | "blocked" | "cancelled";
export type Attempt = {
  n: number; agent: string; started: number; finished: number | null; summary: string; verify_exit: number | null;
  verify_output: string; verdict: string; feedback: string; diff?: string; branch?: string;
};
export type Task = {
  id: string; project: string; title: string; description: string; verify: string; status: TaskStatus; assignee: string;
  goal: string; source: string; priority: number; attempts: Attempt[]; troubleshoot_rounds: number; session: string;
  result: string; question: string; notes: string[]; created: number; updated: number;
  created_by: string; research: string; findings: string; depends_on: string[]; test_report: string;
};

export type Goal = {
  id: string; project: string; title: string; vision: string; success: string[];
  status: "active" | "paused" | "achieved" | "archived"; progress: number; question: string;
  journal: { ts: number; kind: string; text: string }[]; tasks_today: number; planning: boolean; created: number; updated: number;
};

export type Idea = { id: string; project: string; title: string; detail: string; size: "task" | "goal"; status: "new" | "promoted" | "dismissed"; by: string; created: number };
export type MemoryItem = { id: string; project: string; kind: string; text: string; by: string; created: number; score?: number; indexed: boolean };
export type CanvasMeta = { id: string; project: string; title: string; kind: "markdown" | "html" | "code"; by: string; created: number; updated: number; size: number; versions: number };
export type CanvasDoc = { id: string; project: string; title: string; kind: "markdown" | "html" | "code"; content: string; by: string; updated: number; versions: { ts: number; by: string; content: string }[] };
export type FileEntry = { name: string; path: string; dir: boolean; size: number; mtime: number };
export type FileContent = { kind: "text" | "document" | "media" | "binary"; text?: string; size: number; mime: string; mtime: number };
export type Skill = { name: string; description: string; scope: "global" | "project"; files: string[]; path: string };
export type McpServer = {
  id: string; name: string; transport: "stdio" | "http"; command: string; args: string[]; env: Record<string, string>;
  url: string; headers: Record<string, string>; enabled: boolean; status: string; error: string; tools: string[];
};
export type Hook = { id: string; event: string; matcher: string; command: string; timeout: number; enabled: boolean };
export type Provider = { id: string; name: string; kind: "openai" | "anthropic"; base_url: string; api_key: string | null; enabled: boolean; has_key?: boolean };
export type Settings = {
  providers: Provider[];
  models: { big: string; small: string; embed: string; vision: string; ocr: string; escalate: string; context_window: number };
  orchestrator: { enabled: boolean; max_parallel_tasks: number; max_attempts: number; troubleshoot_after: number; troubleshoot_rounds: number; goal_daily_tasks: number; auto_approve_ideas: boolean; idea_interval_hours: number; tick_seconds: number; verify_timeout: number; escalate_after: number; merge_mode: string; git_isolation: boolean };
  approvals: { enabled: boolean; timeout: number; rules: ApprovalRule[] };
  limits: { daily_tokens: number; task_tokens: number; task_minutes: number };
  sandbox: { mode: string; network: boolean; ro_binds: string[]; docker_image: string; timeout: number };
  comfy: { enabled: boolean; url: string; timeout: number; output_dir: string };
  vision: { native_images: boolean; ocr_engine: string; ocr_lang: string; max_image_px: number; recent_images: number };
  flow: Flow;
  workspace: { name: string; allow_viewer_chat: boolean };
  memory_min_similarity: number;
  ui: Record<string, unknown>;
};
export type Flow = {
  strict: boolean; lead_hands_on: boolean; lead_direct_tasks: number; research_budget: number; research_hard_limit: number;
  research_stage: boolean; test_stage: boolean; plans_need_approval: boolean; routes: Record<string, string[]>;
};
export type MemberRole = "owner" | "admin" | "member" | "viewer";
export type Principal = { id: string; name: string; role: MemberRole; color: string; synthetic?: boolean };
export type Presence = { member: string; name: string; color: string; role: string; project: string; session: string; since: number };
export type Member = {
  id: string; name: string; email: string; role: MemberRole; color: string; prefix: string; disabled: boolean;
  created: number; last_seen: number; online?: boolean; where?: Presence | null;
};
export type LiveRun = { session: string; agent: string; project: string; title: string; kind: string; tool: string; started: number; depth: number; parent: string };
export type Status = {
  version: string; tenant: string; uptime: number; bus: { kind: string; healthy: boolean }; database: string; sandbox: string; ocr?: { tesseract: boolean; pdftoppm: boolean; langs: string[] };
  comfy?: { ok: boolean; error?: string; version?: string; devices?: string[]; studios?: Record<string, boolean> };
  providers: Record<string, { ok: boolean; count: number; error?: string }>; models: Settings["models"];
  orchestrator: { state: string; running_tasks?: string[]; planning?: boolean; ideating?: boolean; last_tick?: number };
  live: LiveRun[]; mcp: Record<string, unknown>; mcp_available: boolean; tasks?: Record<string, number>;
};
export type ActivityEvent = { id: number | null; project: string | null; type: string; agent: string | null; data: Record<string, any>; ts: number };
export type UsageRow = { key: string; prompt: number; completion: number; calls: number };
export type Usage = { by_agent: UsageRow[]; by_model: UsageRow[]; by_provider: UsageRow[]; by_day: { day: number; prompt: number; completion: number; calls: number }[]; last_24h: { prompt: number; completion: number; calls: number } };
export type ApiKey = { id: string; name: string; tenant: string; prefix: string; created: number };

// ───────────────────────────────────────────── transport
const TOKEN_KEY = "stage1.token"; // key kept so existing sign-ins survive the rename
export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
}
export function setToken(t: string | null) {
  try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function req<T>(method: string, url: string, body?: unknown, raw?: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.authorization = `Bearer ${token}`;
  if (body !== undefined) headers["content-type"] = "application/json";
  const r = await fetch(url, { method, headers, body: raw ?? (body !== undefined ? JSON.stringify(body) : undefined) });
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    if (r.status === 401) window.dispatchEvent(new Event("stage1:unauthorized"));
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

const q = (o: Record<string, string | number | boolean | undefined | null>) =>
  "?" + Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");

export type ApprovalRule = { tool: string; match: string; action: "allow" | "ask" | "deny"; note: string };
export type Approval = { id: string; project: string; session: string; agent: string; tool: string; arguments: Record<string, unknown>; note: string; ts: number; timeout: number };

export type TraceStep = { ts: number; session: string; agent: string; kind: "say" | "result"; text: string; tool?: string; tools?: { name: string; arguments: string }[] };
export type Trace = { task: string; sessions: string[]; steps: TraceStep[]; usage: { prompt: number; completion: number; calls: number } | null };
export type AuditEntry = { id: number; ts: number; data: { who: string; role: string; method: string; path: string; status: number; ip: string } };

export type TeamTemplate = { id: string; title: string; description: string; agents: string[]; installed: boolean };

export const api = {
  teamTemplates: () => req<TeamTemplate[]>("GET", "/api/team/templates"),
  applyTemplate: (id: string) => req<{ added: string[] }>("POST", `/api/team/templates/${id}`),
  exportTeam: () => req<Record<string, unknown>>("GET", "/api/team/export"),
  importTeam: (bundle: unknown) => req<{ added: string[]; updated: string[] }>("POST", "/api/team/import", bundle),
  trace: (tid: string) => req<Trace>("GET", `/api/tasks/${tid}/trace`),
  audit: () => req<AuditEntry[]>("GET", "/api/audit"),
  approvals: () => req<Approval[]>("GET", "/api/approvals"),
  decideApproval: (id: string, allow: boolean) => req<{ ok: boolean }>("POST", `/api/approvals/${id}`, { allow }),
  authCheck: () => req<{ required: boolean; ok: boolean; member?: Principal | null }>("GET", "/api/auth/check"),
  me: () => req<{ member: Principal; workspace: { id: string; name: string }; open_mode: boolean }>("GET", "/api/me"),
  rotateMyToken: () => req<{ token: string }>("POST", "/api/me/token"),
  members: () => req<{ members: Member[]; online: Presence[] }>("GET", "/api/members"),
  addMember: (b: { name: string; role: MemberRole; email?: string }) => req<{ member: Member; token: string }>("POST", "/api/members", b),
  editMember: (id: string, b: Partial<Member>) => req<Member>("PATCH", `/api/members/${id}`, b),
  removeMember: (id: string) => req<{ ok: boolean }>("DELETE", `/api/members/${id}`),
  status: (project?: string) => req<Status>("GET", "/api/status" + q({ project })),

  projects: () => req<Project[]>("GET", "/api/projects"),
  createProject: (b: { name: string; path: string; description?: string; instructions?: string }) => req<Project>("POST", "/api/projects", b),
  editProject: (id: string, b: Partial<Project>) => req<Project>("PATCH", `/api/projects/${id}`, b),
  deleteProject: (id: string) => req<{ ok: boolean }>("DELETE", `/api/projects/${id}`),
  browse: (path: string) => req<{ path: string; parent: string | null; dirs: string[] }>("GET", "/api/fs/browse" + q({ path })),

  agents: () => req<Agent[]>("GET", "/api/agents"),
  createAgent: (b: Partial<Agent>) => req<Agent>("POST", "/api/agents", b),
  editAgent: (id: string, b: Partial<Agent>) => req<Agent>("PATCH", `/api/agents/${id}`, b),
  deleteAgent: (id: string) => req<{ ok: boolean }>("DELETE", `/api/agents/${id}`),
  resetAgent: (id: string) => req<Agent>("POST", `/api/agents/${id}/reset`),
  live: () => req<{ runs: LiveRun[]; orchestrator: Status["orchestrator"] }>("GET", "/api/team/live"),
  events: (project?: string, before?: number, limit = 150) => req<ActivityEvent[]>("GET", "/api/events" + q({ project, before, limit })),

  sessions: (project: string) => req<Session[]>("GET", "/api/sessions" + q({ project })),
  newSession: (project: string, agent?: string) => req<Session>("POST", "/api/sessions", { project, agent }),
  session: (id: string) => req<{ session: Session; messages: Message[]; running: boolean; subs: string[] }>("GET", `/api/sessions/${id}`),
  editSession: (id: string, b: Partial<Session>) => req<Session>("PATCH", `/api/sessions/${id}`, b),
  deleteSession: (id: string) => req<{ ok: boolean }>("DELETE", `/api/sessions/${id}`),
  send: (id: string, text: string, images?: string[]) => req<{ started?: boolean; steered?: boolean; agent?: string }>("POST", `/api/sessions/${id}/messages`, { text, images }),
  stop: (id: string) => req<{ stopped: boolean }>("POST", `/api/sessions/${id}/stop`),
  attach: (id: string, f: File) => { const fd = new FormData(); fd.append("file", f); return req<{ path: string; name: string; preview: string; image?: boolean; width?: number; height?: number }>("POST", `/api/sessions/${id}/attach`, undefined, fd); },

  tasks: (project: string) => req<Task[]>("GET", "/api/tasks" + q({ project })),
  createTask: (b: { project: string; title: string; description?: string; verify?: string; research?: string; assignee?: string; priority?: number; proposed?: boolean }) => req<Task>("POST", "/api/tasks", b),
  editTask: (id: string, b: Partial<Task>) => req<Task>("PATCH", `/api/tasks/${id}`, b),
  deleteTask: (id: string) => req<{ ok: boolean }>("DELETE", `/api/tasks/${id}`),
  taskAction: (id: string, action: string, text?: string) => req<Task>("POST", `/api/tasks/${id}/action`, { action, text }),

  goals: (project: string) => req<Goal[]>("GET", "/api/goals" + q({ project })),
  createGoal: (b: { project: string; title: string; vision?: string; success?: string[] }) => req<Goal>("POST", "/api/goals", b),
  editGoal: (id: string, b: Partial<Goal>) => req<Goal>("PATCH", `/api/goals/${id}`, b),
  deleteGoal: (id: string) => req<{ ok: boolean }>("DELETE", `/api/goals/${id}`),
  goalAction: (id: string, action: string, text?: string) => req<Goal>("POST", `/api/goals/${id}/action`, { action, text }),

  ideas: (project: string) => req<Idea[]>("GET", "/api/ideas" + q({ project })),
  createIdea: (b: { project: string; title: string; detail?: string; size?: string }) => req<Idea>("POST", "/api/ideas", b),
  editIdea: (id: string, b: Partial<Idea>) => req<Idea>("PATCH", `/api/ideas/${id}`, b),
  deleteIdea: (id: string) => req<{ ok: boolean }>("DELETE", `/api/ideas/${id}`),
  promote: (id: string, as?: string) => req<{ ok: boolean; as: string; id: string }>("POST", `/api/ideas/${id}/promote`, { as }),
  brainstorm: (project: string) => req<Idea[]>("POST", "/api/ideas/brainstorm", { project }),

  memory: (project?: string, qq?: string, kind?: string) => req<MemoryItem[]>("GET", "/api/memory" + q({ project, q: qq, kind })),
  addMemory: (b: { project: string; text: string; kind: string }) => req<MemoryItem>("POST", "/api/memory", b),
  forget: (id: string) => req<{ ok: boolean }>("DELETE", `/api/memory/${id}`),
  reindex: () => req<{ indexed: number }>("POST", "/api/memory/reindex"),

  canvasList: (project: string) => req<CanvasMeta[]>("GET", "/api/canvas" + q({ project })),
  canvas: (id: string) => req<CanvasDoc>("GET", `/api/canvas/${id}`),
  createCanvas: (b: { project: string; title: string; kind: string; content: string }) => req<CanvasDoc>("POST", "/api/canvas", b),
  editCanvas: (id: string, b: Partial<CanvasDoc>) => req<CanvasDoc>("PATCH", `/api/canvas/${id}`, b),
  deleteCanvas: (id: string) => req<{ ok: boolean }>("DELETE", `/api/canvas/${id}`),
  saveCanvas: (id: string, path: string) => req<{ ok: boolean; path: string }>("POST", `/api/canvas/${id}/save`, { path }),

  tree: (project: string, path = "") => req<FileEntry[]>("GET", "/api/files/tree" + q({ project, path })),
  readFile: (project: string, path: string) => req<FileContent>("GET", "/api/files/read" + q({ project, path })),
  writeFile: (project: string, path: string, content: string, expect_mtime?: number) => req<{ ok: boolean; mtime: number }>("PUT", "/api/files/write", { project, path, content, expect_mtime }),
  mkdir: (project: string, path: string) => req<{ ok: boolean }>("POST", "/api/files/mkdir", { project, path }),
  deleteFile: (project: string, path: string) => req<{ ok: boolean }>("DELETE", "/api/files" + q({ project, path })),
  upload: (project: string, path: string, f: File) => { const fd = new FormData(); fd.append("project", project); fd.append("path", path); fd.append("file", f); return req<{ ok: boolean }>("POST", "/api/files/upload", undefined, fd); },
  rawUrl: (project: string, path: string) => "/api/files/raw" + q({ project, path, token: getToken() }),

  skills: (project?: string) => req<Skill[]>("GET", "/api/skills" + q({ project })),
  skill: (name: string, project?: string) => req<Skill & { text: string }>("GET", `/api/skills/${name}` + q({ project })),
  saveSkill: (text: string, scope: string, project?: string) => req<{ name: string }>("PUT", "/api/skills", { text, scope, project }),
  deleteSkill: (name: string, project?: string) => req<{ ok: boolean }>("DELETE", `/api/skills/${name}` + q({ project })),
  uploadSkill: (f: File, scope: string, project?: string) => { const fd = new FormData(); fd.append("file", f); fd.append("scope", scope); fd.append("project", project ?? ""); return req<{ installed: string[] }>("POST", "/api/skills/upload", undefined, fd); },

  mcp: () => req<McpServer[]>("GET", "/api/mcp"),
  addMcp: (b: Partial<McpServer>) => req<McpServer>("POST", "/api/mcp", b),
  importMcp: (json: string) => req<{ added: string[] }>("POST", "/api/mcp/import", { json }),
  editMcp: (id: string, b: Partial<McpServer>) => req<McpServer>("PATCH", `/api/mcp/${id}`, b),
  deleteMcp: (id: string) => req<{ ok: boolean }>("DELETE", `/api/mcp/${id}`),

  hooks: () => req<Hook[]>("GET", "/api/hooks"),
  addHook: (b: Partial<Hook>) => req<Hook>("POST", "/api/hooks", b),
  editHook: (id: string, b: Partial<Hook>) => req<Hook>("PATCH", `/api/hooks/${id}`, b),
  deleteHook: (id: string) => req<{ ok: boolean }>("DELETE", `/api/hooks/${id}`),
  testHook: (id: string) => req<{ exit: number; stdout: string; stderr: string }>("POST", `/api/hooks/${id}/test`, {}),

  settings: () => req<Settings>("GET", "/api/settings"),
  patchSettings: (b: Record<string, unknown>) => req<{ ok: boolean }>("PATCH", "/api/settings", b),
  models: (refresh = false) => req<Record<string, { ok: boolean; models: string[]; error?: string }>>("GET", "/api/models" + q({ refresh })),
  usage: (days = 30, project?: string) => req<Usage>("GET", "/api/usage" + q({ days, project })),
  keys: () => req<ApiKey[]>("GET", "/api/keys"),
  newKey: (name: string) => req<{ key: string }>("POST", "/api/keys", { name }),
  deleteKey: (id: string) => req<{ ok: boolean }>("DELETE", `/api/keys/${id}`),
};
