# STAGE-1 evals

A small benchmark of real coding tasks run through the whole orchestrator (research → build → test → verify →
review → merge). A case passes only if its hidden `check` command succeeds in the finished project.

```bash
python -m evals.run --model lmstudio:qwen/qwen3.8-27b                 # every case once
python -m evals.run --model anthropic:claude-sonnet-5-5 --repeat 3     # variance matters: repeat
python -m evals.run --compare evals/results/A.json evals/results/B.json
python -m evals.run --mock                                             # offline; exercises the harness (runs in CI)
```

Results are saved to `evals/results/*.json` (pass rate, attempts, tokens, seconds per case). Run it before and
after changes to `flow.py`, `orchestrator.py` or prompts and compare. Add cases to `evals/suite.py`; keep them
small, deterministic and checkable with one command.
