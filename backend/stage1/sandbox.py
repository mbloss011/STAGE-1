"""Sandboxed shell execution.

``bwrap``: read-only host, writable project, private /tmp, hidden $HOME, optional network cut-off.
``docker``: throwaway container running as the caller's uid with the project mounted.
``none``: plain subprocess in the project folder (the file tools stay confined either way).
"""

from __future__ import annotations

import asyncio
import os
import shlex
from pathlib import Path

from .config import SandboxSettings, resolve_sandbox_mode
from .gitwork import common_dir_of

MAX_OUTPUT = 30_000


class SandboxUnavailable(RuntimeError):
    pass


def _clip(s: str) -> str:
    if len(s) <= MAX_OUTPUT:
        return s
    half = MAX_OUTPUT // 2
    return f"{s[:half]}\n… [{len(s) - MAX_OUTPUT} characters omitted] …\n{s[-half:]}"


def project_home(cwd: Path) -> Path:
    return cwd / ".stage1" / "home"


def build_argv(cfg: SandboxSettings, cwd: Path, command: str, extra_ro: list[Path] | None = None) -> tuple[list[str], str]:
    mode = resolve_sandbox_mode(cfg.mode)
    cwd = cwd.resolve()
    if mode == "bwrap":
        home = Path.home()
        argv = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
        # hide every home folder, not just ours, and make the folders above $HOME our own: inside the user
        # namespace host root shows up as "nobody", and tools such as HyperFrames refuse caches under
        # directories owned by another account.
        if home.parent != Path("/"):
            argv += ["--tmpfs", str(home.parent)]
        argv += ["--tmpfs", str(home)]
        for b in cfg.ro_binds:
            p = Path(os.path.expanduser(b))
            if p.exists():
                argv += ["--ro-bind", str(p), str(p)]
        for p in extra_ro or []:
            argv += ["--ro-bind", str(p), str(p)]
        # user-level installs (pip --user, npm cache, ...) persist per project, the real $HOME stays hidden
        for sub in (".local", ".cache"):
            keep = project_home(cwd) / sub
            keep.mkdir(parents=True, exist_ok=True)
            # private like a real home: tools (e.g. HyperFrames, pip) refuse group/world-writable caches
            for d in (project_home(cwd), keep):
                if d.stat().st_mode & 0o022:
                    d.chmod(d.stat().st_mode & ~0o022)
            argv += ["--bind", str(keep), str(home / sub)]
        if gd := common_dir_of(cwd):  # task worktree: git needs the main repository's .git to commit
            argv += ["--bind", str(gd), str(gd)]
        argv += ["--bind", str(cwd), str(cwd), "--chdir", str(cwd), "--unshare-pid", "--die-with-parent",
                 "--setenv", "HOME", str(home)]
        if not cfg.network:
            argv.append("--unshare-net")
        argv += ["bash", "-lc", command]
        return argv, mode
    if mode == "docker":
        argv = ["docker", "run", "--rm", "-i", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{cwd}:{cwd}",
                "-w", str(cwd), "--memory", "2g", "--pids-limit", "512"]
        if gd := common_dir_of(cwd):
            argv += ["-v", f"{gd}:{gd}"]
        for p in extra_ro or []:
            argv += ["-v", f"{p}:{p}:ro"]
        if not cfg.network:
            argv += ["--network", "none"]
        argv += [cfg.docker_image, "bash", "-lc", command]
        return argv, mode
    if mode == "unavailable":
        raise SandboxUnavailable(
            "No sandbox available: install bubblewrap (`apt install bubblewrap`), set Settings → Sandbox to docker, "
            "or choose mode 'none' explicitly to run commands without isolation.")
    return ["bash", "-lc", command], "none"


async def run(cfg: SandboxSettings, cwd: Path, command: str, timeout: int | None = None,
              extra_ro: list[Path] | None = None, env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        argv, _ = build_argv(cfg, cwd, command, extra_ro)
    except SandboxUnavailable as e:
        return 126, str(e)
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL, env={**os.environ, **(env or {})}, start_new_session=True)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout or cfg.timeout)
    except TimeoutError:
        try:
            os.killpg(proc.pid, 9)
        except ProcessLookupError:
            pass
        await proc.wait()
        return 124, f"timed out after {timeout or cfg.timeout}s: {shlex.quote(command)[:200]}"
    except asyncio.CancelledError:
        try:
            os.killpg(proc.pid, 9)
        except ProcessLookupError:
            pass
        raise
    return proc.returncode or 0, _clip(out.decode(errors="replace"))
