VENV ?= .venv
PY   := $(VENV)/bin/python

.PHONY: install ui dev-api dev-ui run test lint eval doctor docker
install:            ## venv + backend (editable) + UI deps
	uv venv $(VENV) --python 3.12 || python3 -m venv $(VENV)
	uv pip install --python $(PY) -e "backend[all,dev]" || $(PY) -m pip install -e "backend[all,dev]"
	cd frontend && npm ci
ui:                 ## build the UI into backend/stage1/web/static
	cd frontend && npm run build
run: ui             ## production-style local run on http://127.0.0.1:8770
	$(VENV)/bin/stage1 web
dev-api:            ## API with the orchestrator
	$(VENV)/bin/stage1 web
dev-ui:             ## hot-reloading UI on :5173 proxied to the API
	cd frontend && npm run dev
lint:
	$(PY) -m ruff check backend
test:
	cd backend && ../$(PY) -m pytest -q
	cd frontend && npx tsc -b && npm test
doctor:
	$(VENV)/bin/stage1 doctor
docker:
	docker compose up -d --build
eval:               ## orchestration benchmark (needs a model provider); see backend/evals/README.md
	cd backend && ../$(PY) -m evals.run
