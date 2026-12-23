"""Manage panel accounts from the command line. There is no sign-up page on purpose.

    python tasks.py panelist add <username> "<Display Name>"   # asks for the password twice
    python tasks.py panelist disable <username>                # also signs them out
    python tasks.py panelist enable <username>                 # also clears a lockout
    python tasks.py panelist list                              # accounts and their positions
    python tasks.py panelist assign <username> <REQ-id>        # may review that position
    python tasks.py panelist unassign <username> <REQ-id>

The password is typed with getpass, so it is never shown, stored in shell history, or logged.
A panelist sees only applications for the positions assigned to them (app/assignments.py).
Use dummy names only (CLAUDE.md).
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys

from sqlmodel import Session, col, select

from app.api_jobs import get_jobs
from app.assignments import assign, list_assignments, unassign
from app.auth import MIN_PASSWORD_LEN, create_panelist, set_active
from app.db import get_engine
from app.errors import BeaconError, JobNotFoundError
from app.interview.models import Panelist
from app.jobs import REQ_ID_PATTERN


def _req_id(value: str) -> str:
    value = value.strip().upper()
    if not re.match(REQ_ID_PATTERN, value):
        raise argparse.ArgumentTypeError("a position id looks like REQ-0001")
    return value


def _add(db: Session, username: str, display_name: str) -> None:
    password = getpass.getpass(f"Password for {username} (at least {MIN_PASSWORD_LEN} chars): ")
    if getpass.getpass("Repeat the password: ") != password:
        raise SystemExit("The passwords do not match. Nothing was saved.")
    panelist = create_panelist(db, username, display_name, password)
    print(f"Created panelist {panelist.username!r} ({panelist.display_name}).")


def _list(db: Session) -> None:
    rows = db.exec(select(Panelist).order_by(col(Panelist.username))).all()
    if not rows:
        print("No panelists yet. Add one with: python tasks.py panelist add <username> <name>")
    positions: dict[str, list[str]] = {}
    for username, req_id in list_assignments(db):
        positions.setdefault(username, []).append(req_id)
    for p in rows:
        state = "active" if p.active else "disabled"
        reqs = ", ".join(positions.get(p.username, [])) or "no positions"
        print(f"{p.username:<24} {p.display_name:<28} {state:<9} {reqs}")


def _assign(db: Session, username: str, req_id: str, on: bool) -> None:
    if on:
        try:
            get_jobs().get(req_id)
        except JobNotFoundError:  # a typo, or a position not posted yet: assign, but say so
            print(f"Warning: {req_id} is not in data/jobs.json")
        changed = assign(db, username, req_id)
        print(f"{username}: {'assigned' if changed else 'already assigned'} {req_id}")
    else:
        changed = unassign(db, username, req_id)
        print(f"{username}: {'unassigned' if changed else 'was not assigned'} {req_id}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="panelist", description="Manage panel accounts.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create an account (asks for the password)")
    add.add_argument("username")
    add.add_argument("display_name")
    for name in ("disable", "enable"):
        sub.add_parser(name, help=f"{name} an account").add_argument("username")
    sub.add_parser("list", help="list accounts and their positions")
    for name in ("assign", "unassign"):
        cmd = sub.add_parser(name, help=f"{name} a position (REQ-nnnn)")
        cmd.add_argument("username")
        # The same shape as a position id in data/jobs.json, so a typo is refused here.
        cmd.add_argument("req_id", type=_req_id)
    args = parser.parse_args(argv)

    try:
        with Session(get_engine()) as db:
            if args.command == "add":
                _add(db, args.username, args.display_name)
            elif args.command == "list":
                _list(db)
            elif args.command in ("assign", "unassign"):
                _assign(db, args.username, args.req_id, args.command == "assign")
            else:
                p = set_active(db, args.username, args.command == "enable")
                print(f"{p.username}: {'active' if p.active else 'disabled'}")
    except BeaconError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
