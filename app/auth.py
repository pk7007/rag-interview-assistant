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
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, delete, select

from app.errors import AccountLockedError, LoginFailedError, PanelAuthError, PanelistError
from app.interview.models import Panelist, PanelLogin

log = logging.getLogger(__name__)

MIN_PASSWORD_LEN = 12
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
LOGIN_HOURS = 8
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # ~16 MB and tens of ms per hash on a laptop
_WRONG = "username or password is incorrect"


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
    if len(password) < MIN_PASSWORD_LEN:
        raise PanelistError(f"password must be at least {MIN_PASSWORD_LEN} characters")
    if db.exec(select(Panelist).where(Panelist.username == username)).first() is not None:
        raise PanelistError(f"username {username!r} is already taken")
    panelist = Panelist(
        username=username, display_name=display_name.strip(), password_hash=hash_password(password)
    )
    db.add(panelist)
    db.commit()
    db.refresh(panelist)
    return panelist


def set_active(db: Session, username: str, active: bool) -> Panelist:
    panelist = db.exec(select(Panelist).where(Panelist.username == username.lower())).first()
    if panelist is None:
        raise PanelistError(f"no panelist {username!r}")
    panelist.active = active
    db.add(panelist)
    if not active:  # disabling also signs them out everywhere
        db.exec(delete(PanelLogin).where(col(PanelLogin.panelist_id) == panelist.id))
    db.commit()
    db.refresh(panelist)
    return panelist


# ---- login, logout, current panelist --------------------------------------------------------


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(db: Session, username: str, password: str) -> tuple[str, Panelist, datetime]:
    """Check the password and return (token, panelist, expires_at). Raises on any failure."""
    panelist = db.exec(
        select(Panelist).where(Panelist.username == username.strip().lower())
    ).first()
    if panelist is None:
        verify_password(password, _DUMMY_HASH)  # same cost as a wrong password
        raise LoginFailedError(_WRONG)
    now = _now()
    if panelist.locked_until is not None and _aware(panelist.locked_until) > now:
        raise AccountLockedError("too many wrong passwords; try again in a few minutes")
    if not verify_password(password, panelist.password_hash) or not panelist.active:
        panelist.failed_logins += 1
        if panelist.failed_logins >= MAX_FAILED_LOGINS:
            panelist.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            panelist.failed_logins = 0
            log.warning("panelist %s locked after repeated failed logins", panelist.id)
        db.add(panelist)
        db.commit()
        raise LoginFailedError(_WRONG)

    panelist.failed_logins = 0
    panelist.locked_until = None
    db.add(panelist)
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=LOGIN_HOURS)
    assert panelist.id is not None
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
