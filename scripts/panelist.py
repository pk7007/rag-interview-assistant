"""Manage panel accounts from the command line. There is no sign-up page on purpose.

    python tasks.py panelist add <username> "<Display Name>"   # asks for the password twice
    python tasks.py panelist disable <username>                # also signs them out
    python tasks.py panelist enable <username>
    python tasks.py panelist list

The password is typed with getpass, so it is never shown, stored in shell history, or logged.
Use dummy names only (CLAUDE.md).
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlmodel import Session, col, select

from app.auth import MIN_PASSWORD_LEN, create_panelist, set_active
from app.config import get_settings
from app.db import _engine
from app.errors import BeaconError
from app.interview.models import Panelist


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
    for p in rows:
        print(f"{p.username:<24} {p.display_name:<28} {'active' if p.active else 'disabled'}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="panelist", description="Manage panel accounts.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create an account (asks for the password)")
    add.add_argument("username")
    add.add_argument("display_name")
    for name in ("disable", "enable"):
        sub.add_parser(name, help=f"{name} an account").add_argument("username")
    sub.add_parser("list", help="list accounts")
    args = parser.parse_args(argv)

    with Session(_engine(get_settings().db_path)) as db:
        try:
            if args.command == "add":
                _add(db, args.username, args.display_name)
            elif args.command == "list":
                _list(db)
            else:
                p = set_active(db, args.username, args.command == "enable")
                print(f"{p.username}: {'active' if p.active else 'disabled'}")
        except BeaconError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
