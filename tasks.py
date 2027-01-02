"""Same targets as the Makefile, for machines without `make` (e.g. this Windows laptop).

Usage: python tasks.py <target>
  Python: install, ingest, run, test, test-all, lint, eval, eval-scoring-run, eval-scoring,
          regrade-scoring-run, jd-requirements
  Panel accounts: panelist add <username> "<Name>" | disable | enable | list
                  | assign <username> <REQ-id> | unassign <username> <REQ-id>
  Delete applications: purge --session <id> | --older-than <days>  (add --yes to delete)
  Front end (in frontend/): ui-install, ui-dev, ui-test, ui-build, ui-check
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = str(ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))
LINT_PATHS = ["app", "tests", "scripts", "tasks.py"]
UI = ROOT / "frontend"
SNAPSHOTS = ROOT / "artifacts" / "ui-snapshots"
COPY_LINT = ROOT / ".claude" / "skills" / "taste-skill" / "scripts" / "copy-lint.mjs"

# Node is often installed per-user on Windows and not on PATH; add that folder if it exists.
_NODE_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs"
ENV = dict(os.environ)
if _NODE_DIR.is_dir():
    ENV["PATH"] = f"{_NODE_DIR}{os.pathsep}{ENV.get('PATH', '')}"
NPM = shutil.which("npm", path=ENV["PATH"]) or "npm"
NPX = shutil.which("npx", path=ENV["PATH"]) or "npx"
NODE = shutil.which("node", path=ENV["PATH"]) or "node"

TASKS: dict[str, list[list[str]]] = {
    "install": [
        [sys.executable, "-m", "venv", ".venv"],
        [PY, "-m", "pip", "install", "--upgrade", "pip"],
        [PY, "-m", "pip", "install", "-r", "requirements.txt"],
        [PY, "-m", "pip", "install", "-e", ".", "--no-deps"],
    ],
    "ingest": [[PY, "scripts/ingest.py"]],
    "run": [[PY, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", "8000"]],
    "test": [[PY, "-m", "pytest", "-m", "not slow"]],
    "test-all": [[PY, "-m", "pytest"]],
    "lint": [
        [PY, "-m", "ruff", "check", *LINT_PATHS],
        [PY, "-m", "ruff", "format", "--check", *LINT_PATHS],
    ],
    "eval": [[PY, "scripts/eval_retrieval.py"]],
    "eval-scoring-run": [[PY, "scripts/eval_scoring_run.py"]],  # needs Ollama
    "eval-scoring": [[PY, "scripts/eval_scoring.py"]],
    "regrade-scoring-run": [[PY, "scripts/regrade_scoring_run.py"]],  # no model needed
    "jd-requirements": [[PY, "scripts/jd_requirements.py"]],  # JD bullet -> question matches
    "panelist": [[PY, "scripts/panelist.py"]],  # extra arguments are passed through
    "purge": [[PY, "scripts/purge.py"]],  # extra arguments are passed through
    # Front end (run inside frontend/). `ui-dev` proxies /api to `run` on port 8000.
    "ui-install": [[NPM, "ci"]],
    "ui-dev": [[NPM, "run", "dev"]],
    "ui-test": [[NPM, "test"]],
    "ui-build": [[NPM, "run", "typecheck"], [NPM, "run", "build"]],
    "ui-check": [
        [NPX, "impeccable", "detect", "src/"],
        [NPX, "vitest", "run", "src/test/render-snapshots.test.tsx"],
    ],
}


def _copy_lint() -> list[str]:
    """copy-lint takes file paths, so list the snapshots the render test just wrote."""
    return [NODE, str(COPY_LINT), *sorted(str(p) for p in SNAPSHOTS.glob("*.html"))]


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("panelist", "purge"):  # these take their own arguments
        cmd = [*TASKS[argv[0]][0], *argv[1:]]
        return subprocess.run(cmd, cwd=ROOT, env=ENV, check=False).returncode
    if len(argv) != 1 or argv[0] not in TASKS:
        print(f"usage: python tasks.py <{'|'.join(TASKS)}>")
        return 2
    name = argv[0]
    is_ui = name.startswith("ui-")
    cmds = list(TASKS[name])
    if name == "ui-check":
        SNAPSHOTS.mkdir(parents=True, exist_ok=True)
        ENV["SNAPSHOT_DIR"] = str(SNAPSHOTS)
    for cmd in cmds:
        print("$", " ".join(cmd), flush=True)
        code = subprocess.run(cmd, cwd=UI if is_ui else ROOT, env=ENV, check=False).returncode
        if code != 0:
            return code
    if name == "ui-check":
        cmd = _copy_lint()
        print("$", " ".join(cmd), flush=True)
        return subprocess.run(cmd, cwd=ROOT, env=ENV, check=False).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
