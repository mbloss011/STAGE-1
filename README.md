<p align="center"><img src="frontend/public/stage1-logo.png" width="320" alt="STAGE-1"></p>

# STAGE-1 by SIOPS

Shared workspaces where **humans and a team of AI agents** work inside your project folders together. A Lead
talks with the people on the workspace and routes the work. The Planner breaks it down, the Researcher
digs, Builders build, the Tester validates, the Reviewer judges and the Troubleshooter unblocks. A
deterministic **orchestrator** moves tasks between them, and **flow control** keeps each role in its lane.
It runs on local models (LM Studio, Ollama, vLLM, llama.cpp) or hosted ones (Anthropic, OpenAI, OpenRouter,
DeepSeek, NVIDIA NIM, Gemini), with any mix per agent.

The feature set and UI are modelled on [Cadence](https://github.com/Cashbeario/CADENCE), a single-agent
coding app, and extended to multiple agents.

| | |
|---|---|
| **Chat** | Streaming replies, thinking, tool cards, steering (send while it works), `Esc` to stop, attachments; **images** (attach, drop or paste) go straight to the model. `@name` hands a message to a specific teammate. **Delegations show live**: each teammate's card streams its current tool and text, then its report, with a link to its full transcript. |
| **Team** | The live roster: who is working on what, with which tool, for how long. Configure any agent (model, tools, prompt, concurrency, colour), add your own specialists, disable built-ins. A handoff timeline shows every delegation and task transition. |
| **Board** | Tasks as a kanban across the state machine. The detail drawer shows each attempt: builder report, verify exit code and output, reviewer feedback, troubleshooter guidance. Approve, stop, steer, answer, re-run. |
| **Goals** | Long-horizon objectives with success criteria. The Planner assesses progress (0–100%), queues 1–3 tasks at a time, re-plans after each batch, asks you when stuck, and declares the goal achieved. Journal, notes, pause/resume, daily task budget. |
| **Ideas** | An inbox the Lead fills on a heartbeat (or on demand). Promote to a task or goal; nothing runs until you do. |
| **Files / Canvas** | File explorer and editor (Markdown, CSV, PDF, Word, PowerPoint, Excel, notebooks, media). Shared canvas documents with version history; agents re-read your edits. |
| **Memory** | Facts, lessons (distilled by the Reviewer from every task), episodes, preferences. Hybrid semantic + keyword search; relevant lessons go into every agent's prompt. |
| **Usage** | Token accounting per agent, model, provider and day. |
| **Vision & OCR** | Agents see chat images natively; `view_image` asks a vision model about any image, screenshot or PDF page; `ocr` extracts text (tesseract or a vision/document model such as granite-docling); `read_file` OCRs images and scanned PDF pages automatically. Falls back to text when a model rejects images. |
| **Media (ComfyUI)** | Your local ComfyUI studio nodes as agent tools: `generate_image`, `character_sheet`, `character_variations` (expression / outfit / background), `scene_still` (keyframes), `generate_video` (LTX keyframe chains or animate), `voice` (clone / speak, Qwen3-TTS), `generate_music` (ACE-Step), `comfy_studio` (any studio endpoint). Outputs land in the project under `media/comfy/`. |
| **Built-in skills** | `remotion-video` (React → video), `hyperframes-video` (HTML + GSAP → video), `blender-3d` (headless bpy modelling, renders, turntables, GLB/FBX/STL/USD export), `comfy-media` (character → keyframes → video → voice → edit workflow). Override any of them by saving a skill with the same name. |
| **Extensions** | [Agent Skills](https://agentskills.io) (SKILL.md + scripts/references/assets, zip upload), MCP servers (stdio / streamable HTTP, or paste a Claude Desktop `mcpServers` block), and shell hooks. All hot-reloaded. |

## Workspaces: humans + agents

A workspace holds projects, an agent team and its **members** (people). Everyone on it shares the same chats,
board, goals, canvas and memory. The sidebar shows who is online and which chat they are in. Messages,
tasks, goals and notes record who wrote them, and agents see `[Name]` in front of each human message.

| Role | Can |
|---|---|
| owner | everything, including managing other owners |
| admin | configure agents, settings, extensions, projects and members |
| member | chat with the team; create, steer and approve tasks, goals and ideas; edit files |
| viewer | read only (optionally chat: Settings → Members) |

Add people under **Settings → Members** (each gets a token, shown once) or with
`stage1 member --name "Dana" --role member`. On loopback you are the local owner. A member token still
identifies you there.

## How the work flows

```
 humans ──chat──▶ Lead ── plan_work ──▶ Planner ── ordered tasks (research Qs, deps, verify) ──┐
                   │ delegate (routes enforced)                                                 ▼
                   ├──▶ Researcher                           ORCHESTRATOR (state machine, no LLM)
                   └──▶ Builder / Tester / Troubleshooter / specialists

 pending ─(deps done)─▶ researching (Researcher answers the task's questions)
         ─▶ active (Builder builds from the findings)
         ─▶ testing (Tester validates, when there is no verify command, and may add one)
         ─▶ evaluating (verify command + Reviewer) ─pass─▶ done ─▶ lesson → memory
                 │fail
                 ├─ N failures in a row ─▶ troubleshooting (Troubleshooter) ─▶ pending / blocked: asks a human
                 └─ otherwise retry with feedback, until attempts run out ─▶ failed
```

**Flow control** (Settings → Flow, on by default) enforces hand-offs in code. Prompts alone are not
relied on:

- The **Lead coordinates**. It has no file-editing, shell or web tools. Multi-step work goes through
  `plan_work`, which runs the Planner and queues its tasks. Only one direct `create_task` is allowed
  per turn.
- The **Planner plans**. It asks the Researcher instead of researching, and puts open questions into
  each task's `research` field.
- The **Builder builds**. It has no web access. After 15 read/search calls without a change it is told
  to ask the Researcher, and after 30 the exploration tools refuse.
- **Delegation routes** (who may hand work to whom) form an editable matrix. Refused hand-offs show in
  the activity feed.
- **A verify command's exit code outranks every model verdict**, including the Tester's.

## Quick start (local)

```bash
make install          # .venv + backend + UI deps   (needs Python ≥3.11, Node ≥20, uv or pip)
make ui               # build the web UI
.venv/bin/stage1 doctor
.venv/bin/stage1 web --open          # http://127.0.0.1:8770
```

The default project is `~/.stage1/workspaces/default`, or set `STAGE1_DEFAULT_PROJECT=/path`. Add more
projects from the switcher at the top of the sidebar.

Development: `make dev-api` and `make dev-ui` (Vite on :5173 with hot reload, proxied to the API).
Tests: `make test` (backend, type check and UI tests). Lint: `make lint`.

## Configuration

Runtime settings (providers, model roles, orchestrator limits, sandbox) are edited in **Settings**,
stored per workspace in the database and applied immediately. Process-level settings come from the
environment:

| Variable | Default | |
|---|---|---|
| `STAGE1_HOME` | `~/.stage1` | data dir: SQLite DB, global skills, workspaces |
| `DATABASE_URL` | SQLite in `STAGE1_HOME` | `postgresql+asyncpg://…` for PostgreSQL |
| `STAGE1_BUS` | `local` | `nats` to share live events across replicas (`NATS_URL`, `NATS_AUTH_TOKEN`) |
| `STAGE1_HOST` / `STAGE1_PORT` | `127.0.0.1` / `8770` | binding off-loopback requires a token |
| `STAGE1_TOKEN` | — | admin token; auto-generated and printed when binding to a network address |
| `STAGE1_DAEMON` | `1` | `0` = API only (run exactly one orchestrator replica) |
| `STAGE1_BIG_MODEL`, `STAGE1_SMALL_MODEL` | LM Studio models | `provider:model` |
| `STAGE1_VISION_MODEL` | the big model | model for `view_image` (must accept images) |
| `STAGE1_COMFY_URL` | `http://127.0.0.1:8188` | ComfyUI with the studio custom nodes |
| `LMSTUDIO_URL`, `OLLAMA_URL`, `*_API_KEY` | | providers; hosted ones enable themselves when their key is set |

Model references are `provider:model` (e.g. `anthropic:claude-sonnet-5-5`, `lmstudio:qwen/qwen3.8-27b`) or
`@big` / `@small`, which follow Settings → Models. Each agent can use a different model.

**Vision** (Settings → Vision): OCR engine (`auto` = tesseract when installed, else the OCR model), OCR
languages, image downscale size, and whether chat images go to the agent's own model. Install
`tesseract-ocr` and `poppler-utils` for local OCR of images and scanned PDFs.

**Media** (Settings → Media): ComfyUI URL, job timeout and output folder; turn the media tools off to
hide them from agents. ComfyUI must be running with the studio custom nodes (character_studio,
voice_studio, motion_studio, brand_studio, music_studio). The status chips show which studios answer.

**Skills that render video or 3D** run their CLIs in the sandbox and need network access the first time
(npm packages, Remotion's headless Chrome, the Blender download into the sandbox's persistent `~/.local`).

## Guard rails and operations

| | |
|---|---|
| **Sandbox by default** | `auto` uses bubblewrap and *refuses* agent shell commands when none is installed. Running without isolation needs mode `none`, chosen explicitly. `stage1 doctor` and Settings → Sandbox warn about it. |
| **Git isolation** | In a git project every task works on its own branch and worktree (`~/.stage1/worktrees`). The Reviewer sees the diff, a failing task never touches your folder, and a passing one is merged (or pushed as a pull request with `gh`: Settings → Orchestrator → *When a task passes*). Merge conflicts block the task with a question. |
| **Limits** | Settings → Limits: tokens per day, tokens per task, minutes per task. A task that hits one is blocked with a question instead of running away. |
| **Approvals** | Settings → Approvals: regex rules per tool. `ask` pauses the agent until a human approves or denies it in the UI (destructive `rm -rf`, `git push`, `sudo`, `curl … | sh` and similar are on by default); unanswered requests are denied after a timeout. |
| **Escalation** | Set an escalation model in Settings → Models; a task moves to it after N failed attempts, so cheap models do the easy work. |
| **Trace and cost** | Every task's drawer has a Trace: each tool call in order, with tokens and model calls for that task. |
| **Audit log** | Settings → Access: who changed settings, members, keys, agents, extensions and approvals. Tokens and API keys can expire (`--expires-days`). |
| **Teams** | Add ready-made squads (web, docs, data) from the Team page, or export and import a whole team as JSON. |
| **Backup** | `stage1 backup [--workspaces]` (safe while running) and `stage1 restore FILE`. Database upgrades are versioned migrations. |
| **Evals** | `make eval` runs a benchmark of real coding tasks through the whole flow against your models and saves pass rate, attempts, tokens and time. See `backend/evals/README.md`. |
| **Start fast** | `stage1 init ./my-project --demo` creates a git project, registers it and queues a starter task. |

## Security

- **Loopback by default, without a token.** Requests must carry a loopback `Host` (blocks DNS
  rebinding) and a loopback `Origin` (blocks other sites driving your agents).
- **Off loopback, every request needs a token**: the admin token, or an API key (`stage1 key --workspace
  NAME`, or Settings → Access). **Workspaces are isolated**: each workspace's projects, agents, tasks,
  memory and usage are separate. Inside a workspace, member roles decide who can configure what.
- Agent shell commands are refused when no sandbox is available (see Guard rails).
- File tools are always confined to the project folder (symlink-safe). `bash`, verify commands and
  skill scripts run in the sandbox. **bwrap** gives a read-only host, a writable project, a private
  `/tmp` and a hidden `$HOME`; only `~/.local` and `~/.cache` persist per project, under
  `.stage1/home`, so `pip install --user` works. **docker** runs a throwaway container as your uid.
- Project files are served with `Content-Security-Policy: sandbox`; canvas HTML renders in a sandboxed
  iframe.
- Provider keys are never sent back to the browser (masked); keys can reference `$ENV_VARS`.
- Hooks, MCP servers and skill scripts run with your privileges. Only install ones you trust.

## Deploy

```bash
cp .env.example .env            # set STAGE1_TOKEN and providers
docker compose up -d --build                                  # app (SQLite, in-process bus)
docker compose --profile scale up -d                          # + PostgreSQL + NATS (set DATABASE_URL, STAGE1_BUS)
docker compose --profile scale --profile monitoring up -d     # + Prometheus + Grafana
```

The image runs as a non-root user, keeps data in `/data` and projects in `/workspace`, and exposes
`/healthz`, `/readyz` and Prometheus `/metrics` (LLM requests, tokens and latency per provider/model,
tool calls, task transitions, active agents, HTTP, WebSocket clients). In the container the sandbox
defaults to `none`, because the container itself is the isolation boundary.

To scale out, run several API replicas with `STAGE1_DAEMON=0` behind a load balancer, plus one replica
with the orchestrator, all on PostgreSQL + NATS.

## Layout

```
backend/stage1/
  api.py            app factory, auth guard, audit, static UI
  routes/           HTTP + WebSocket routes by area (system, workspace, projects, agents, sessions, work, knowledge, extensions, live)
  auth.py           tokens, roles, permission helpers
  gitwork.py        per-task git branches/worktrees, merge, pull requests
  approvals.py      human approval gates for risky tool calls
  migrations.py     versioned schema migrations
  backup.py         backup and restore
  templates.py      ready-made specialist squads
  core.py           service container: settings, events, workspaces, presence, seed team
  agent.py          the agent loop: streaming, parallel tools, steering, compaction, delegation
  orchestrator.py   task state machine (research → build → test → review), goal planner, ideas
  flow.py           flow control: role tool limits, delegation routes, research budget, plan_work tasks
  runs.py           live run registry (chat, steering, stop, Team view)
  team.py           default roster and role prompts
  tools.py          files, bash, memory, canvas, web, team tools, skills, MCP
  llm.py            OpenAI-compatible + Anthropic adapters, retries, usage
  db.py             SQLAlchemy Core store (SQLite / PostgreSQL)
  bus.py            local or NATS event bus
  vision.py         image encoding, vision-model calls, tesseract/pdftoppm OCR
  comfy.py          ComfyUI client: studio build → queue → wait → download
  media_tools.py    image / character / video / voice / music tools
  builtin_skills/   remotion-video, hyperframes-video, blender-3d, comfy-media
  memory.py skills.py mcp_host.py hooks.py sandbox.py documents.py observability.py cli.py
backend/evals/      benchmark suite and runner (python -m evals.run)
backend/tests/      agent loop, flow control, delegation, FSM, planner, scheduler, API, members & isolation
frontend/src/       React + Tailwind UI (views/, components/, lib/)
```

The CLI command is `stage1`; the Python package is `stage1`, configuration uses `STAGE1_*` environment variables, and data lives in `~/.stage1`.
