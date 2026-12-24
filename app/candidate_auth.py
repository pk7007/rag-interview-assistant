"""Candidate access token (P03): the session id alone no longer opens an interview.

Applying returns a random token once. Only its SHA-256 is stored, with an expiry, the same way
panel sign-in tokens are kept (app/auth.py). The candidate screens send it as
`Authorization: Bearer <token>`. A missing, wrong or expired token gives the same 404 as an
unknown session, so a guessed or leaked session id reveals nothing.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlmodel import Session

from app.errors import ApplicationConflictError, SessionNotFoundError
from app.interview.models import InterviewSession

# An interview takes minutes; a day leaves room for a break without keeping access open long.
TOKEN_TTL = timedelta(hours=24)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def attach_token(session: InterviewSession, token: str, *, replay: bool = False) -> None:
    """Stage the digest in the caller's transaction. Retries keep the original deadline."""
    now = datetime.now(UTC)
    if replay:
        expires = session.candidate_token_expires
        if expires is None or expires.replace(tzinfo=UTC) <= now:
            raise ApplicationConflictError("This application has expired. Start a new application.")
    else:
        session.candidate_token_expires = now + TOKEN_TTL
    session.candidate_token_hash = _digest(token)


def check_token(
    db: Session, session_id: str, token: str | None, now: datetime | None = None
) -> InterviewSession:
    """The session, if `token` opens it now; otherwise the unknown-session error (404)."""
    session = db.get(InterviewSession, session_id)
    expires = session.candidate_token_expires if session else None
    if session is None or not token or not session.candidate_token_hash or expires is None:
        raise SessionNotFoundError("no such interview")
    if expires.tzinfo is None:  # SQLite returns naive datetimes; they were stored as UTC
        expires = expires.replace(tzinfo=UTC)
    # compare_digest: the comparison time does not depend on how much of the hash matches
    if not hmac.compare_digest(session.candidate_token_hash, _digest(token)):
        raise SessionNotFoundError("no such interview")
    if (now or datetime.now(UTC)) >= expires:
        raise SessionNotFoundError("no such interview")
    return session
