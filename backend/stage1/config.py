"""Configuration.

Two layers:

* ``BootConfig``: process-level settings read once from the environment (data dir, database, bus,
  bind address, auth). Changing these needs a restart.
* ``Settings``: runtime settings (providers, model roles, orchestrator limits, sandbox, ...). Stored in
  the database per tenant, editable from the UI and applied immediately.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .approvals import ApprovalSettings


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


class BootConfig(BaseModel):
    home: Path
    database_url: str
    bus: str = "local"  # local | nats
    nats_url: str = "nats://127.0.0.1:4222"
    nats_token: str | None = None
    host: str = "127.0.0.1"
    port: int = 8770
    auth_token: str | None = None  # bootstrap admin token (required when binding off-loopback)
    log_json: bool = False
    daemon: bool = True

    @classmethod
    def from_env(cls) -> BootConfig:
        home = Path(_env("STAGE1_HOME", str(Path.home() / ".stage1"))).expanduser()
        home.mkdir(parents=True, exist_ok=True)
        old = home / "aistack.db"  # data from before the rename to STAGE-1
        if old.exists() and not (home / "stage1.db").exists():
            for f in home.glob("aistack.db*"):
                f.rename(home / f.name.replace("aistack", "stage1", 1))
        return cls(
            home=home,
            database_url=_env("DATABASE_URL", f"sqlite+aiosqlite:///{home / 'stage1.db'}"),
            bus=_env("STAGE1_BUS", "local"),
            nats_url=_env("NATS_URL", "nats://127.0.0.1:4222"),
            nats_token=_env("NATS_AUTH_TOKEN"),
            host=_env("STAGE1_HOST", "127.0.0.1"),
            port=int(_env("STAGE1_PORT", "8770")),
            auth_token=_env("STAGE1_TOKEN"),
            log_json=_env("STAGE1_LOG_JSON", "0") in ("1", "true", "yes"),
            daemon=_env("STAGE1_DAEMON", "1") in ("1", "true", "yes"),
        )

    @property
    def loopback(self) -> bool:
        return self.host in ("127.0.0.1", "localhost", "::1")


# ─────────────────────────────────────────────────────────────── runtime settings
class Provider(BaseModel):
    id: str
    name: str
    kind: str = "openai"  # openai (any OpenAI-compatible server) | anthropic
    base_url: str
    api_key: str | None = None  # literal, or "$ENV_NAME"
    enabled: bool = True

    def resolved_key(self) -> str | None:
        k = self.api_key
        if k and k.startswith("$"):
            return os.environ.get(k[1:])
        return k


class ModelRoles(BaseModel):
    """Model references are ``provider_id:model_name``."""

    big: str = "lmstudio:ornith-1.5-9b"
    small: str = "lmstudio:liquid/lfm2-1.2b"
    embed: str = "lmstudio:text-embedding-nomic-embed-text-v1.5"
    vision: str = ""  # model for view_image; empty = the big model
    ocr: str = ""  # model for OCR when the engine is "model"; empty = the vision model
    context_window: int = 32768
    escalate: str = ""  # stronger model a task moves to after `orchestrator.escalate_after` failed attempts; empty = never


class OrchestratorSettings(BaseModel):
    enabled: bool = True
    max_parallel_tasks: int = 2
    max_attempts: int = 3  # builder attempts per task (each troubleshooter round adds one)
    troubleshoot_after: int = 2  # consecutive failed attempts before the troubleshooter takes over
    troubleshoot_rounds: int = 1
    goal_daily_tasks: int = 20
    auto_approve_ideas: bool = False
    idea_interval_hours: float = 6.0
    tick_seconds: float = 2.0
    verify_timeout: int = 300
    escalate_after: int = 2  # failed attempts before the builder is swapped for models.escalate (if set)
    merge_mode: str = "merge"  # merge: merge passing tasks into the main folder | pr: push the branch and open a pull request (gh)
    git_isolation: bool = True  # each task works on its own git branch + worktree (git projects only) and is merged on pass


class LimitSettings(BaseModel):
    """Spend and runtime guard rails for autonomous work (0 = unlimited). Chats you start yourself are never cut off."""

    daily_tokens: int = 0  # prompt+completion tokens per workspace per day; the orchestrator pauses new work above it
    task_tokens: int = 0  # tokens one task may use across all attempts and helpers before it is blocked for a human
    task_minutes: int = 0  # wall-clock minutes one task attempt cycle may run before it is blocked for a human


class SandboxSettings(BaseModel):
    mode: str = "auto"  # auto (bwrap, else refuse) | bwrap | docker | none (explicit opt-out: no isolation)
    network: bool = True
    ro_binds: list[str] = Field(default_factory=list)
    docker_image: str = "python:3.12-slim"
    timeout: int = 120


class VisionSettings(BaseModel):
    native_images: bool = True  # send chat image attachments to the agent's own model
    ocr_engine: str = "auto"  # auto (tesseract if installed, else model) | tesseract | model | off
    ocr_lang: str = "eng"  # tesseract languages, e.g. "eng+deu"
    max_image_px: int = 1568  # long-side downscale before sending to a model
    recent_images: int = 4  # images older than this are replaced by placeholders to save context


class ComfySettings(BaseModel):
    enabled: bool = True  # media tools are offered to agents only when on
    url: str = "http://127.0.0.1:8188"
    timeout: int = 3600  # seconds to wait for one job (video can be slow)
    output_dir: str = "media/comfy"  # inside the project


class FlowSettings(BaseModel):
    """How work moves between roles. With ``strict`` on, hand-offs are enforced in code, not only asked for
    in prompts: the Lead coordinates instead of building, the Builder builds instead of researching."""

    strict: bool = True
    lead_hands_on: bool = False  # let the Lead edit files and run commands itself
    lead_direct_tasks: int = 1  # create_task calls per Lead turn before it must use plan_work
    research_budget: int = 15  # Builder read/search calls since its last write before it is nudged
    research_hard_limit: int = 30  # ... before exploration tools refuse and it must ask the Researcher
    research_stage: bool = True  # tasks with research questions go to the Researcher before the Builder
    test_stage: bool = True  # the Tester validates tasks that have no verify command
    plans_need_approval: bool = False  # tasks from plan_work start as "proposed" for a human to approve
    routes: dict[str, list[str]] = Field(default_factory=lambda: {
        "lead": ["researcher", "executor", "tester", "troubleshooter", "specialist"],
        "planner": ["researcher"],
        "executor": ["researcher", "tester", "troubleshooter"],
        "troubleshooter": ["researcher", "tester"],
        "tester": ["troubleshooter"],
        "specialist": ["researcher"],
        "researcher": [],
        "evaluator": [],
    })


class WorkspaceSettings(BaseModel):
    name: str = "STAGE-1 Workspace"
    allow_viewer_chat: bool = False


class Settings(BaseModel):
    providers: list[Provider] = Field(default_factory=list)
    models: ModelRoles = Field(default_factory=ModelRoles)
    orchestrator: OrchestratorSettings = Field(default_factory=OrchestratorSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    limits: LimitSettings = Field(default_factory=LimitSettings)
    approvals: ApprovalSettings = Field(default_factory=ApprovalSettings)
    vision: VisionSettings = Field(default_factory=VisionSettings)
    comfy: ComfySettings = Field(default_factory=ComfySettings)
    flow: FlowSettings = Field(default_factory=FlowSettings)
    workspace: WorkspaceSettings = Field(default_factory=WorkspaceSettings)
    memory_min_similarity: float = 0.35
    ui: dict[str, Any] = Field(default_factory=dict)

    def provider(self, pid: str) -> Provider | None:
        return next((p for p in self.providers if p.id == pid), None)


def default_providers() -> list[Provider]:
    ps = [
        Provider(id="lmstudio", name="LM Studio", base_url=_env("LMSTUDIO_URL", "http://127.0.0.1:1234/v1")),
        Provider(id="ollama", name="Ollama", base_url=_env("OLLAMA_URL", "http://127.0.0.1:11434/v1"), enabled=False),
    ]
    hosted = [
        ("openai", "OpenAI", "openai", "https://api.openai.com/v1", "OPENAI_API_KEY"),
        ("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY"),
        ("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
        ("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
        ("nvidia", "NVIDIA NIM", "openai", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
        ("google", "Google Gemini", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", "GOOGLE_API_KEY"),
    ]
    for pid, name, kind, url, env in hosted:
        ps.append(Provider(id=pid, name=name, kind=kind, base_url=url, api_key=f"${env}", enabled=bool(_env(env))))
    return ps


def default_settings() -> Settings:
    s = Settings(providers=default_providers())
    if big := _env("STAGE1_BIG_MODEL"):
        s.models.big = big
    if small := _env("STAGE1_SMALL_MODEL"):
        s.models.small = small
    if vision := _env("STAGE1_VISION_MODEL"):
        s.models.vision = vision
    if comfy := _env("STAGE1_COMFY_URL"):
        s.comfy.url = comfy
    if mode := _env("STAGE1_SANDBOX"):
        s.sandbox.mode = mode
    return s


def resolve_sandbox_mode(mode: str) -> str:
    if mode != "auto":
        return mode
    if shutil.which("bwrap"):
        return "bwrap"
    return "unavailable"  # never silently run agent shell commands unsandboxed; "none" must be chosen explicitly


def deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out
