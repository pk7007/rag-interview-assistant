"""Delete applications for good: database rows, the CV file and the answer vectors.

    python tasks.py purge --session <id> [--session <id> ...]      # shows what would go
    python tasks.py purge --older-than 30                           # sessions over 30 days old
    python tasks.py purge --older-than 30 --yes                     # actually delete

Without --yes nothing is deleted: the counts show what would be removed. Output is counts
only, never names, ids or answer text. Sessions with an answer still being scored are skipped;
run it again once scoring has finished. --older-than also skips interviews the candidate can
still continue (token not yet expired), and sweeps CV files and answer vectors left over from
an earlier purge. --session deletes a live interview too, as asked. See app/purge.py.
"""

from __future__ import annotations

import argparse
import sys

from sqlmodel import Session

from app.config import get_settings
from app.db import get_engine
from app.deps import get_answer_index
from app.errors import BeaconError
from app.purge import PurgeCounts, orphan_ids, purge_sessions, sessions_older_than


def _days(value: str) -> int:
    try:
        days = int(value)
    except ValueError:
        days = -1
    if days < 0:
        raise argparse.ArgumentTypeError("--older-than takes a number of days (0 or more)")
    return days


def _report(counts: PurgeCounts, dry_run: bool) -> None:
    verb = "would remove" if dry_run else "removed"
    print(
        f"{verb}: {counts.sessions} session(s), {counts.rows} database row(s), "
        f"{counts.cv_files} CV file(s), {counts.answer_vectors} answer vector(s)"
    )
    if counts.skipped_scoring:
        print(f"skipped {counts.skipped_scoring} session(s) still being scored; try again later")
    if counts.skipped_open:
        print(f"skipped {counts.skipped_open} interview(s) the candidate can still continue")
    if counts.file_errors:
        print(
            f"{counts.file_errors} file or vector deletion(s) failed; run the same command "
            "again (--older-than also finds what is left)"
        )
    if dry_run:
        print("Nothing was deleted. Add --yes to delete.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="purge", description="Delete applications for good.")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--session", action="append", metavar="ID", help="a session id")
    which.add_argument("--older-than", type=_days, metavar="DAYS", help="sessions older than")
    parser.add_argument("--yes", action="store_true", help="delete (otherwise only count)")
    args = parser.parse_args(argv)

    try:
        cv_dir, index = get_settings().cv_dir, get_answer_index()
        with Session(get_engine()) as db:
            if args.session:
                ids = [s.strip() for s in args.session]
            else:
                ids = sessions_older_than(db, args.older_than) + orphan_ids(db, cv_dir, index)
            counts = purge_sessions(
                db, ids, cv_dir, index, dry_run=not args.yes, skip_open=not args.session
            )
    except BeaconError as exc:
        print(f"Error: {type(exc).__name__}", file=sys.stderr)  # no ids or text in the output
        return 1
    _report(counts, dry_run=not args.yes)
    return 1 if counts.file_errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
