"""Run the eval suite against real models and report pass rate, attempts, tokens and time.

    python -m evals.run --model lmstudio:qwen/qwen3.8-27b            # all cases once
    python -m evals.run --model anthropic:claude-sonnet-5-5 --repeat 3 --cases fizzbuzz,fix-bug
    python -m evals.run --mock                                       # offline: tests the harness itself
    python -m evals.run --compare evals/results/a.json evals/results/b.json

A case passes when its hidden ``check`` command exits 0 in the finished project, whatever the agents claimed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from stage1.config import BootConfig
from stage1.core import DEFAULT_TENANT as T
from stage1.core import Stack
from stage1.models import Project, Task
from stage1.orchestrator import Orchestrator

from .suite import CASES, Case

RESULTS = Path(__file__).parent / "results"
TERMINAL = ("done", "failed", "blocked", "cancelled")


def shell(cwd: Path, cmd: str, timeout: int = 120) -> tuple[int, str]:
    p = subprocess.run(["bash", "-lc", cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)[-1500:]


def seed(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    shell(root, "git init -q -b main && git add -A && git -c user.name=eval -c user.email=e@e commit -qm seed")


async def run_case(case: Case, model: str | None, mock: bool, wall: int, sandbox: str) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"stage1-eval-{case.id}-") as tmp:
        base = Path(tmp)
        root = base / "project"
        root.mkdir()
        seed(root, case.files)
        os.environ["STAGE1_DEFAULT_PROJECT"] = str(base / "default")
        boot = BootConfig(home=base / "home", database_url=f"sqlite+aiosqlite:///{base / 'eval.db'}", daemon=False)
        boot.home.mkdir(parents=True, exist_ok=True)
        stack = Stack(boot)
        if mock:
            from .mock import MockLLM
            stack.llm = MockLLM(case)  # type: ignore[assignment]
        await stack.start()
        patch: dict = {"sandbox": {"mode": sandbox}, "orchestrator": {"idea_interval_hours": 0}}
        if model:
            patch["models"] = {"big": model, "small": model}
        if mock:
            patch["models"] = {"big": "fake:m", "small": "fake:m"}
        await stack.patch_settings(T, patch)
        project = Project(name=case.id, path=str(root))
        await stack.db.put(T, "project", project)
        task = Task(project=project.id, title=case.title, description=case.description, verify=case.verify,
                    research=case.research)
        await stack.db.put(T, "task", task, project=project.id)
        orch = stack.orchestrator = Orchestrator(stack)
        t0 = time.time()
        status, err = "?", ""
        try:
            async with asyncio.timeout(wall):
                while True:
                    cur = await stack.db.get(T, "task", task.id, Task)
                    status = cur.status
                    if status in TERMINAL:
                        break
                    if status == "pending":
                        agent = await orch._pick_executor(T, cur)
                        await orch.run_task(T, cur.id, agent, project)
                    else:
                        await asyncio.sleep(0.2)
        except TimeoutError:
            status, err = "timeout", f"exceeded {wall}s"
        except Exception as e:  # noqa: BLE001
            status, err = "error", f"{type(e).__name__}: {e}"
        secs = time.time() - t0
        cur = await stack.db.get(T, "task", task.id, Task)
        u = await stack.db.usage_summary(T, 0)
        tokens = sum(r["prompt"] + r["completion"] for r in u["by_model"])
        calls = sum(r["calls"] for r in u["by_model"])
        code, out = shell(root, case.check)
        await stack.stop()
        return {"case": case.id, "passed": code == 0, "task_status": status, "attempts": len(cur.attempts) if cur else 0,
                "tokens": tokens, "llm_calls": calls, "seconds": round(secs, 1), "check_output": "" if code == 0 else out,
                "error": err, "tags": case.tags}


def summarize(results: list[dict]) -> dict:
    n = len(results)
    passed = sum(r["passed"] for r in results)
    return {"cases": n, "passed": passed, "pass_rate": round(passed / n, 3) if n else 0.0,
            "mean_attempts": round(statistics.mean(r["attempts"] for r in results), 2) if n else 0,
            "mean_tokens": int(statistics.mean(r["tokens"] for r in results)) if n else 0,
            "mean_seconds": round(statistics.mean(r["seconds"] for r in results), 1) if n else 0}


def show(report: dict) -> None:
    print(f"\nmodel: {report['model']}   cases: {report['summary']['cases']}")
    print(f"{'case':<22}{'pass':<6}{'status':<10}{'tries':<7}{'tokens':<10}{'sec':<7}")
    for r in report["results"]:
        print(f"{r['case']:<22}{'yes' if r['passed'] else 'NO':<6}{r['task_status']:<10}{r['attempts']:<7}{r['tokens']:<10}{r['seconds']:<7}")
    s = report["summary"]
    print(f"\npass rate {s['pass_rate']:.0%} ({s['passed']}/{s['cases']}) · mean attempts {s['mean_attempts']} · "
          f"mean tokens {s['mean_tokens']:,} · mean {s['mean_seconds']}s")


def compare(a: Path, b: Path) -> None:
    ra, rb = json.loads(a.read_text()), json.loads(b.read_text())
    print(f"{'':<22}{ra['model'][:26]:<28}{rb['model'][:26]:<28}")
    for k in ("pass_rate", "mean_attempts", "mean_tokens", "mean_seconds"):
        print(f"{k:<22}{ra['summary'][k]!s:<28}{rb['summary'][k]!s:<28}")
    ids = sorted({r["case"] for r in ra["results"]} | {r["case"] for r in rb["results"]})
    for cid in ids:
        def rate(rep: dict) -> str:
            rs = [r for r in rep["results"] if r["case"] == cid]
            return f"{sum(r['passed'] for r in rs)}/{len(rs)}" if rs else "-"
        print(f"  {cid:<20}{rate(ra):<28}{rate(rb):<28}")


async def main_async(args: argparse.Namespace) -> int:
    cases = [c for c in CASES if not args.cases or c.id in args.cases.split(",")]
    if not cases:
        print("no matching cases", file=sys.stderr)
        return 2
    results = []
    for rep in range(args.repeat):
        for c in cases:
            print(f"· {c.id} (run {rep + 1}/{args.repeat}) …", file=sys.stderr, flush=True)
            results.append(await run_case(c, args.model, args.mock, args.timeout, args.sandbox))
    report = {"model": "mock" if args.mock else (args.model or "default"), "when": time.strftime("%Y-%m-%d %H:%M:%S"),
              "summary": summarize(results), "results": results}
    show(report)
    if not args.mock:
        RESULTS.mkdir(exist_ok=True)
        out = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{(args.model or 'default').replace('/', '_').replace(':', '_')}.json"
        out.write_text(json.dumps(report, indent=2))
        print(f"saved {out}")
    return 0 if report["summary"]["passed"] == report["summary"]["cases"] else 1


def main() -> None:
    ap = argparse.ArgumentParser(prog="evals.run")
    ap.add_argument("--model", help="provider:model used for every role (default: the configured big/small models)")
    ap.add_argument("--cases", help="comma-separated case ids")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per case")
    ap.add_argument("--sandbox", default="auto", help="auto | bwrap | docker | none")
    ap.add_argument("--mock", action="store_true", help="offline run with scripted answers (tests the harness)")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"), type=Path)
    args = ap.parse_args()
    if args.compare:
        compare(*args.compare)
        return
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
