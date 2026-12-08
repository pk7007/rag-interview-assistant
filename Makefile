# Windows venv layout; on Linux/macOS run `make PY=.venv/bin/python <target>`.
# No `make` on Windows? `python tasks.py <target>` runs the same commands.
PY ?= .venv/Scripts/python
LINT_PATHS = app tests scripts tasks.py

.PHONY: install ingest run test test-all lint eval

install:
	python -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r requirements.txt
	$(PY) -m pip install -e . --no-deps

ingest:
	$(PY) scripts/ingest.py

run:
	@echo "make run (API + UI) arrives in Phase 2."

test:
	$(PY) -m pytest -m "not slow"

test-all:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check $(LINT_PATHS)
	$(PY) -m ruff format --check $(LINT_PATHS)

eval:
	$(PY) scripts/eval_retrieval.py
