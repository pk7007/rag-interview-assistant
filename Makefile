# Windows venv layout; on Linux/macOS run `make PY=.venv/bin/python <target>`.
# No `make` on Windows? `python tasks.py <target>` runs the same commands.
PY ?= .venv/Scripts/python
LINT_PATHS = app tests scripts tasks.py

.PHONY: install ingest run test test-all lint eval eval-scoring-run eval-scoring regrade-scoring-run jd-requirements panelist purge ui-install ui-dev ui-test ui-build ui-check

install:
	python -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r requirements.txt
	$(PY) -m pip install -e . --no-deps

ingest:
	$(PY) scripts/ingest.py

# API on http://127.0.0.1:8000 (docs at /docs). Run `make ui-dev` alongside it for the web app.
run:
	$(PY) -m uvicorn app.api:app --host 127.0.0.1 --port 8000

test:
	$(PY) -m pytest -m "not slow"

test-all:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check $(LINT_PATHS)
	$(PY) -m ruff format --check $(LINT_PATHS)

eval:
	$(PY) scripts/eval_retrieval.py

# Scoring eval. eval-scoring-run needs Ollama (scores the dummy answer set, writes the blind
# human score sheet); eval-scoring compares AI vs the human scores people filled in.
eval-scoring-run:
	$(PY) scripts/eval_scoring_run.py

eval-scoring:
	$(PY) scripts/eval_scoring.py

# Re-apply today's grounding check to the replies stored in results/scoring_run.json (no model).
regrade-scoring-run:
	$(PY) scripts/regrade_scoring_run.py

# Which bank questions test each job-description bullet (for the panel's candidate list).
jd-requirements:
	$(PY) scripts/jd_requirements.py

# Panel accounts, e.g. make panelist ARGS='add panel.asha "Asha (dummy)"'
# or make panelist ARGS='assign panel.asha REQ-1001' (a panelist sees only assigned positions)
panelist:
	$(PY) scripts/panelist.py $(ARGS)

# Delete applications for good, e.g. make purge ARGS='--older-than 30' (add --yes to delete)
purge:
	$(PY) scripts/purge.py $(ARGS)

# Front end (React + Vite, in frontend/). Needs Node 20+ on PATH.
ui-install:
	cd frontend && npm ci

ui-dev:
	cd frontend && npm run dev

ui-test:
	cd frontend && npm test

ui-build:
	cd frontend && npm run typecheck && npm run build

# Design gates: impeccable's anti-pattern scan, then copy-lint on every rendered screen.
ui-check:
	mkdir -p artifacts/ui-snapshots
	cd frontend && npx impeccable detect src/
	cd frontend && SNAPSHOT_DIR=../artifacts/ui-snapshots npx vitest run src/test/render-snapshots.test.tsx
	node .claude/skills/taste-skill/scripts/copy-lint.mjs artifacts/ui-snapshots/*.html
