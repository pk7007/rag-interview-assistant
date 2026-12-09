"""Panel sign-in: password hashing, login with lockout, and session tokens. Standard library only.

Design, in short:
- Passwords are hashed with scrypt and a random salt. scrypt is deliberately slow and memory-hungry,
  so a copied database cannot be brute-forced cheaply.
- A login returns a random token. Only its SHA-256 is stored, so the database never holds a
  token that works. Tokens expire after LOGIN_HOURS.
- Five wrong passwords in a row lock the account for LOCK_MINUTES. Every failure gives the same
  message, and an unknown username still costs one hash, so an attacker cannot tell which part
  was wrong or which usernames exist.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select, update

from app.errors import AccountLockedError, LoginFailedError, PanelAuthError, PanelistError
from app.interview.models import Panelist, PanelLogin

log = logging.getLogger(__name__)

MIN_PASSWORD_LEN = 12
MAX_PASSWORD_LEN = 256  # the login API refuses longer ones, so accounts must not have them
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
LOGIN_HOURS = 8
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # ~16 MB and tens of ms per hash on a laptop
_WRONG = "username or password is incorrect"
# At most 2 scrypt hashes at once (~16 MB each): a flood of login attempts cannot exhaust
# memory and starve the interview endpoints.
_HASHING = threading.BoundedSemaphore(2)


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(moment: datetime) -> datetime:
    """SQLite returns datetimes without a timezone; they were stored in UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


# ---- passwords ------------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """'scrypt$<salt hex>$<hash hex>'. A new random salt every time."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    with _HASHING:
        digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(digest, expected)  # same time however many bytes match


# A real hash of a random password: checked when the username is unknown, so that case takes
# as long as a wrong password and does not reveal which usernames exist.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


# ---- accounts (used by scripts/panelist.py) -------------------------------------------------


def create_panelist(db: Session, username: str, display_name: str, password: str) -> Panelist:
    username = username.strip().lower()
    if not username or not display_name.strip():
        raise PanelistError("username and display name are required")
    if not MIN_PASSWORD_LEN <= len(password) <= MAX_PASSWORD_LEN:
        raise PanelistError(f"password must be {MIN_PASSWORD_LEN} to {MAX_PASSWORD_LEN} characters")
    display_name = display_name.strip()
    # Display names are shown on reports, so two panelists must not share one.
    if db.exec(select(Panelist).where(Panelist.display_name == display_name)).first():
        raise PanelistError(f"display name {display_name!r} is already used")
    panelist = Panelist(
        username=username, display_name=display_name, password_hash=hash_password(password)
    )
    db.add(panelist)
    try:
        db.commit()
    except IntegrityError as exc:  # the unique username index is the real guard
        db.rollback()
        raise PanelistError(f"username {username!r} is already taken") from exc
    db.refresh(panelist)
    return panelist


def set_active(db: Session, username: str, active: bool) -> Panelist:
    """Disable (signs out everywhere) or enable (also clears a lockout) an account."""
    username = username.strip().lower()
    panelist = db.exec(select(Panelist).where(Panelist.username == username)).first()
    if panelist is None:
        raise PanelistError(f"no panelist {username!r}")
    panelist.active = active
    if active:
        panelist.failed_logins = 0
        panelist.locked_until = None
    db.add(panelist)
    if not active:  # disabling also signs them out everywhere
        db.exec(delete(PanelLogin).where(col(PanelLogin.panelist_id) == panelist.id))
    db.commit()
    db.refresh(panelist)
    return panelist


# ---- login, logout, current panelist --------------------------------------------------------


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _is_locked(panelist: Panelist, now: datetime) -> bool:
    return panelist.locked_until is not None and _aware(panelist.locked_until) > now


def _record_failure(db: Session, panelist: Panelist, now: datetime) -> None:
    """Count one wrong password. The increment is done by the database (not read-add-write in
    Python), so many guesses sent at the same moment are all counted and the lock still trips."""
    pid = panelist.id
    db.exec(
        update(Panelist)
        .where(col(Panelist.id) == pid)
        .values(failed_logins=col(Panelist.failed_logins) + 1)
    )
    db.exec(
        update(Panelist)
        .where(col(Panelist.id) == pid, col(Panelist.failed_logins) >= MAX_FAILED_LOGINS)
        .values(failed_logins=0, locked_until=now + timedelta(minutes=LOCK_MINUTES))
    )
    db.commit()
    db.refresh(panelist)
    log.info("failed panel login for panelist %s", pid)
    if _is_locked(panelist, now):
        log.warning("panelist %s locked after repeated failed logins", pid)


def login(db: Session, username: str, password: str) -> tuple[str, Panelist, datetime]:
    """Check the password and return (token, panelist, expires_at). Raises on any failure.

    Accepted risk: a locked account answers 423 (not the generic 401), which tells a caller
    that this username exists. Panelists need to know why they cannot sign in, and the app
    only listens on 127.0.0.1.
    """
    panelist = db.exec(
        select(Panelist).where(Panelist.username == username.strip().lower())
    ).first()
    if panelist is None:
        verify_password(password, _DUMMY_HASH)  # same cost as a wrong password
        raise LoginFailedError(_WRONG)
    now = _now()
    if _is_locked(panelist, now):
        raise AccountLockedError("too many wrong passwords; try again in a few minutes")
    if not verify_password(password, panelist.password_hash) or not panelist.active:
        _record_failure(db, panelist, now)
        raise LoginFailedError(_WRONG)
    db.refresh(panelist)  # a guess running in parallel may have locked it during the hash
    if _is_locked(panelist, now):
        raise AccountLockedError("too many wrong passwords; try again in a few minutes")

    panelist.failed_logins = 0
    panelist.locked_until = None
    db.add(panelist)
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=LOGIN_HOURS)
    if panelist.id is None:  # cannot happen for a stored row; keeps the type checker honest
        raise LoginFailedError(_WRONG)
    db.add(
        PanelLogin(token_hash=_token_hash(token), panelist_id=panelist.id, expires_at=expires_at)
    )
    # Expired logins are cleaned up here, so the table does not grow forever.
    db.exec(delete(PanelLogin).where(col(PanelLogin.expires_at) < now))
    db.commit()
    db.refresh(panelist)
    log.info("panelist %s signed in", panelist.id)
    return token, panelist, expires_at


def current_panelist(db: Session, token: str | None) -> Panelist:
    """The signed-in panelist for this token, or PanelAuthError."""
    if not token:
        raise PanelAuthError("sign in to the panel first")
    row = db.get(PanelLogin, _token_hash(token))
    if row is None or _aware(row.expires_at) <= _now():
        raise PanelAuthError("your panel sign-in has ended; sign in again")
    panelist = db.get(Panelist, row.panelist_id)
    if panelist is None or not panelist.active:
        raise PanelAuthError("your panel sign-in has ended; sign in again")
    return panelist


def logout(db: Session, token: str) -> None:
    db.exec(delete(PanelLogin).where(col(PanelLogin.token_hash) == _token_hash(token)))
    db.commit()
