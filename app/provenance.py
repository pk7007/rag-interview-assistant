"""Where a results file came from: written into every results/*.json by the eval scripts."""

from __future__ import annotations

import subprocess

from app.config import PROJECT_ROOT


def git_commit() -> str | None:
    """Short hash of the checked-out commit, or None outside a git checkout."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None
