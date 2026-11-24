# Contributing

```bash
make install        # venv, backend (editable, with dev tools) and UI dependencies
make lint test      # ruff, pytest, tsc
make ui             # build the UI
```

- Keep role rules in `backend/stage1/flow.py` (enforced in code), not only in prompts.
- Add a test for every behaviour change. Backend tests live in `backend/tests`.
- Database changes need a migration in `backend/stage1/migrations.py`.
- Run `make eval` before changing orchestration or flow logic and compare pass rates.
