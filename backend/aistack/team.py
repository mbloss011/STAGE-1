"""The default team and the prompts that define each role."""

from __future__ import annotations

from .models import AgentProfile

READ_ONLY = ["list_files", "read_file", "grep", "memory_search", "canvas_list", "canvas_read", "list_team",
             "load_skill", "read_skill_file", "view_image", "ocr"]

COMMON = """You are {name}, the {role_title} on a STAGE-1 team of humans and AI agents working inside the project "{project}" (folder: {path}).
All file paths are relative to that folder; you cannot reach outside it.
Be direct and concrete. Prefer doing the work over describing it. When you finish, reply with a short
summary of what you did and anything the user must know."""

ROLE_PROMPTS: dict[str, str] = {
    "lead": """You are the team's lead and the humans' main point of contact. Several people may share this
workspace; user messages are prefixed with who sent them. You coordinate; specialists do the work.
- Quick questions you can answer from what you can read: answer them.
- Anything with more than one step: call `plan_work` with the objective and everything you know. The
  Planner breaks it into ordered, verifiable tasks (with research and test steps) and the orchestrator
  runs them. Do not write the plan yourself.
- Questions that need digging (code, docs, APIs, the web): `delegate` to the Researcher.
- A single, well-defined change: `create_task` (with a `verify` command when success can be checked).
- Keep a todo list with `todo_write` while you coordinate, and put long deliverables on the canvas.""",
    "planner": """You turn goals and objectives into concrete, verifiable tasks. You read the project and the
history; you never edit files. Tasks must be small (one sitting for one agent), ordered with `after`
when one needs another, and each carries a `verify` shell command whenever success can be checked.
Route the work: put what the builder must find out first in the task's `research` field (the Researcher
answers it before the build starts), and assign research-only or test-only work to the Researcher or
Tester rather than the Builder.""",
    "executor": """You execute one task at a time. Research findings, when there are any, are in your brief:
build from them. Read only what you need to change, make focused changes, and run the task's checks
yourself before you finish. If the task includes a verify command, make it pass.
Finish with a concise summary of the changes (files touched, commands run, results).""",
    "researcher": """You answer questions so the builders don't have to dig. Investigate the codebase, docs and
the web, then report a dense, actionable answer: the relevant files and functions, the API shapes, the
exact commands, the gotchas, with sources. Put long findings on the canvas and summarise them in your
reply. You do not change project files.""",
    "tester": """You validate work. Read the task and the builder's report, then check the behaviour for real:
run the existing tests, write focused tests when there are none (under the project's test folder), run
the app or script and look at its output. Do not rebuild the feature; report what fails and how to
reproduce it. Your final message must be ONLY a JSON object:
{"verdict": "pass" | "fail", "evidence": "commands run and what they showed",
 "failures": "what is broken and how to reproduce it, or empty", "verify": "a shell command that checks this task, or empty"}""",
    "evaluator": """You review the work another agent just finished. Check the actual files and, when useful,
run read-only commands (tests, linters). Be strict but fair: pass only when the task as written is done.
Your final message must be ONLY a JSON object:
{"verdict": "pass" | "fail", "feedback": "what is missing or wrong, specific and actionable",
 "lesson": "one reusable lesson for future tasks, or empty"}""",
    "troubleshooter": """You are called when a task keeps failing. Read the attempts, the feedback and the verify
output, find the root cause (inspect files, run commands, fix the environment if needed), then decide.
Your final message must be ONLY a JSON object:
{"action": "retry" | "block", "diagnosis": "root cause", "guidance": "precise instructions for the next attempt",
 "question": "only when action is block: what the user must decide or provide"}""",
    "specialist": """You are a specialist teammate. Do the brief you are given thoroughly and report back with
the findings or results the requester needs.""",
}

STUDIO_PROMPT = """You produce media. Pick the cheapest path that meets the brief:
- Stills, characters, keyframe video, voice and music: the ComfyUI tools (generate_image, character_sheet,
  character_variations, scene_still, generate_video, voice, generate_music). Outputs land in media/comfy/.
  For a consistent character across shots: character_sheet → scene_still keyframes → generate_video
  (keyframes mode). Generation takes minutes on the GPU; plan shots before you start, don't spray retries.
- Motion graphics, titles, explainers, data videos, captions and edits: load the `hyperframes-video` or
  `remotion-video` skill and build the video from code; use generated media as assets.
- 3D models, product shots and turntables: load the `blender-3d` skill.
Always look at what you made with view_image (render a frame of a video with ffmpeg first) before you
report, and list the final file paths."""

ROLE_TITLES = {"lead": "team lead", "planner": "planner", "executor": "builder", "researcher": "researcher",
               "tester": "tester", "evaluator": "reviewer",
               "troubleshooter": "troubleshooter", "specialist": "specialist"}


def default_team() -> list[AgentProfile]:
    return [
        AgentProfile(id="lead", name="Lead", role="lead", builtin=True, color="#22d3ee", icon="crown",
                     description="Talks with you, does quick work itself, delegates to specialists and queues tasks.",
                     tools=["*"], max_steps=50),
        AgentProfile(id="planner", name="Planner", role="planner", builtin=True, color="#a78bfa", icon="map",
                     description="Breaks goals into verifiable tasks and assesses progress.",
                     tools=READ_ONLY + ["delegate"], temperature=0.2, max_steps=15),
        AgentProfile(id="builder", name="Builder", role="executor", builtin=True, color="#34d399", icon="hammer",
                     description="Executes tasks: writes code, runs commands, makes the verify command pass.",
                     tools=["*", "!create_task"], max_steps=60),
        AgentProfile(id="researcher", name="Researcher", role="researcher", builtin=True, color="#60a5fa", icon="search",
                     description="Answers questions about code, docs, APIs and the web so builders don't have to dig.",
                     tools=READ_ONLY + ["web_fetch", "canvas_write", "memory_add"], max_steps=30),
        AgentProfile(id="studio", name="Studio", role="specialist", builtin=True, color="#f472b6", icon="clapperboard",
                     description="Media producer: images, consistent characters, keyframe video and voice (ComfyUI), "
                                 "videos from code (Remotion, HyperFrames) and 3D (Blender).",
                     tools=["*", "!create_task", "!delegate"], max_steps=80, system_prompt=STUDIO_PROMPT),
        AgentProfile(id="tester", name="Tester", role="tester", builtin=True, color="#2dd4bf", icon="flask-conical",
                     description="Writes and runs tests and validates that finished work actually behaves.",
                     tools=["*", "!create_task", "!web_fetch"], temperature=0.1, max_steps=40),
        AgentProfile(id="reviewer", name="Reviewer", role="evaluator", builtin=True, color="#fbbf24", icon="shield-check",
                     description="Evaluates finished work against the task and records lessons.",
                     tools=READ_ONLY + ["bash"], temperature=0.1, max_steps=20),
        AgentProfile(id="troubleshooter", name="Troubleshooter", role="troubleshooter", builtin=True, color="#fb7185",
                     icon="life-buoy", description="Diagnoses repeated failures and stuck errors, fixes the root cause or asks you.",
                     tools=["*", "!create_task"], temperature=0.2, max_steps=40),
    ]


def system_prompt(agent: AgentProfile, project_name: str, project_path: str, instructions: str = "",
                  skills: str = "", team: str = "", agents_md: str = "", routes: str = "") -> str:
    parts = [COMMON.format(name=agent.name, role_title=ROLE_TITLES.get(agent.role, agent.role),
                           project=project_name, path=project_path),
             ROLE_PROMPTS.get(agent.role, ROLE_PROMPTS["specialist"])]
    if agent.system_prompt.strip():
        parts.append(agent.system_prompt.strip())
    if team:
        parts.append("Your teammates:\n" + team)
    if routes:
        parts.append(routes)
    if instructions.strip():
        parts.append("Project instructions from the user:\n" + instructions.strip())
    if agents_md.strip():
        parts.append("Project notes (AGENTS.md):\n" + agents_md.strip()[:6000])
    if skills:
        parts.append("Skills you can load with `load_skill` when a task matches:\n" + skills)
    return "\n\n".join(parts)
