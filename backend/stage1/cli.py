"""STAGE-1 by SIOPS command line: ``stage1 web`` (server + orchestrator), ``stage1 doctor``, ``stage1 member``,
``stage1 key``."""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import shutil
import sys
import webbrowser

from .config import BootConfig, resolve_sandbox_mode
from .observability import setup_logging


def cmd_web(args: argparse.Namespace) -> None:
    import uvicorn

    from .api import create_app

    boot = BootConfig.from_env()
    boot.host, boot.port = args.host or boot.host, args.port or boot.port
    if args.no_daemon:
        boot.daemon = False
    if not boot.loopback and not boot.auth_token:
        boot.auth_token = secrets.token_urlsafe(32)
        print(f"\n  Binding to {boot.host}: an admin token is required.\n  STAGE1_TOKEN={boot.auth_token}\n", file=sys.stderr)
    setup_logging(boot.log_json, args.log_level)
    url = f"http://{'127.0.0.1' if boot.host in ('0.0.0.0', '::') else boot.host}:{boot.port}"
    print(f"  STAGE-1 by SIOPS → {url}  (data: {boot.home}, db: {boot.database_url.split('://')[0]}, bus: {boot.bus})", file=sys.stderr)
    if args.open:
        webbrowser.open(url)
    uvicorn.run(create_app(boot), host=boot.host, port=boot.port, log_level="warning", proxy_headers=True)


def cmd_doctor(args: argparse.Namespace) -> None:
    from .core import DEFAULT_TENANT, Stack

    async def go() -> int:
        boot = BootConfig.from_env()
        boot.daemon = False
        stack = Stack(boot)
        await stack.db.init()
        s = await stack.settings(DEFAULT_TENANT)
        bad = 0

        def line(ok: bool, label: str, detail: str = "") -> None:
            nonlocal bad
            bad += 0 if ok else 1
            print(f"  {'✓' if ok else '✗'} {label:<22} {detail}")

        print(f"STAGE-1 doctor  (home {boot.home})")
        line(True, "database", boot.database_url.split("@")[-1])
        models = await stack.llm.list_models(s, refresh=True)
        for pid, v in models.items():
            line(v["ok"], f"provider {pid}", f"{len(v['models'])} models" if v["ok"] else v.get("error", ""))
        for role in ("big", "small", "embed"):
            ref = getattr(s.models, role)
            pid, _, m = ref.partition(":")
            ok = m in models.get(pid, {}).get("models", [])
            line(ok, f"model {role}", ref + ("" if ok else "  (not listed by the provider)"))
        mode = resolve_sandbox_mode(s.sandbox.mode)
        line(mode in ("bwrap", "docker"), "sandbox", mode if mode in ("bwrap", "docker") else f"{mode}: agent shell commands are {'UNSANDBOXED' if mode == 'none' else 'refused'}")
        line(bool(shutil.which("git")), "git", shutil.which("git") or "missing")
        if boot.bus == "nats":
            try:
                await stack.bus.start()
                line(stack.bus.healthy, "nats", boot.nats_url)
                await stack.bus.stop()
            except Exception as e:  # noqa: BLE001
                line(False, "nats", str(e))
        line(stack.mcp.available(), "mcp sdk", "installed" if stack.mcp.available() else "pip install 'stage1[mcp]'")
        await stack.llm.close()
        await stack.db.close()
        return 1 if bad else 0

    sys.exit(asyncio.run(go()))


def cmd_key(args: argparse.Namespace) -> None:
    from .api import create_api_key
    from .core import Stack

    async def go() -> None:
        boot = BootConfig.from_env()
        boot.daemon = False
        stack = Stack(boot)
        await stack.db.init()
        await stack.ensure_tenant(args.tenant)
        print(await create_api_key(stack, args.tenant, args.name))
        await stack.llm.close()
        await stack.db.close()

    asyncio.run(go())


def cmd_member(args: argparse.Namespace) -> None:
    from .api import create_member
    from .core import Stack
    from .models import Member

    async def go() -> None:
        boot = BootConfig.from_env()
        boot.daemon = False
        stack = Stack(boot)
        await stack.db.init()
        await stack.ensure_tenant(args.workspace)
        if args.list:
            for m in await stack.db.list(args.workspace, "member", Member):
                print(f"  {m.id}  {m.role:<7} {m.name}{'  (disabled)' if m.disabled else ''}")
        else:
            m, raw = await create_member(stack, args.workspace, args.name, args.role, args.email)
            print(f"  {m.name} ({m.role}) added to workspace {args.workspace!r}. Their token (shown once):\n  {raw}")
        await stack.llm.close()
        await stack.db.close()

    asyncio.run(go())


def main() -> None:
    ap = argparse.ArgumentParser(prog="stage1", description="STAGE-1 by SIOPS: human + AI agent team workspaces")
    sub = ap.add_subparsers(dest="cmd")
    w = sub.add_parser("web", help="run the web app, API and orchestrator")
    w.add_argument("--host")
    w.add_argument("--port", type=int)
    w.add_argument("--open", action="store_true")
    w.add_argument("--no-daemon", action="store_true", help="API only; no background orchestrator")
    w.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    sub.add_parser("doctor", help="check providers, models, sandbox and services")
    m = sub.add_parser("member", help="add a human member to a workspace (prints their access token), or --list")
    m.add_argument("--workspace", "--tenant", dest="workspace", default="default")
    m.add_argument("--name", default="Member")
    m.add_argument("--role", default="member", choices=["owner", "admin", "member", "viewer"])
    m.add_argument("--email", default="")
    m.add_argument("--list", action="store_true")
    k = sub.add_parser("key", help="create a service API key for a workspace (acts as an admin)")
    k.add_argument("--tenant", "--workspace", dest="tenant", default="default")
    k.add_argument("--name", default="cli")
    args = ap.parse_args()
    {"web": cmd_web, "doctor": cmd_doctor, "key": cmd_key, "member": cmd_member}.get(args.cmd or "web", cmd_web)(args)


if __name__ == "__main__":
    main()
