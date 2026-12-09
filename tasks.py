"""Same targets as the Makefile, for machines without `make` (e.g. this Windows laptop).

Usage: python tasks.py <install|ingest|run|test|test-all|lint|eval>
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = str(ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))
LINT_PATHS = ["app", "tests", "scripts", "tasks.py"]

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
}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in TASKS:
        print(f"usage: python tasks.py <{'|'.join(TASKS)}>")
        return 2
    for cmd in TASKS[argv[0]]:
        print("$", " ".join(cmd), flush=True)
        code = subprocess.run(cmd, cwd=ROOT, check=False).returncode
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
