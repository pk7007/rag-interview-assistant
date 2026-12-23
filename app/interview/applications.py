"""One application per browser key (the optional Idempotency-Key on POST /sessions).

A reload or a network retry of the same form must not create a second session, and must not
let a changed form reuse the old one. Only a SHA-256 digest of the key is stored, beside the
session id: no extra copy of applicant data.
"""

from __future__ import annotations

import hashlib

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.cv import CvFile
from app.errors import ApplicationConflictError
from app.interview.models import ApplicationReceipt, CandidateCV, CandidateProfile

# Set by the server, not typed by the candidate, so they may differ between two sends.
_IGNORED = {"session_id", "created_at", "job_title"}


def reserve_or_replay(
    db: Session, session_id: str, key: str, profile: CandidateProfile, cv: CvFile
) -> str | None:
    """Reserve `key` for the new `session_id` (None: go on and store the application).

    If the key was used before for the same application and CV, return that session's id so
    the caller answers with it. If the form or CV changed, raise ApplicationConflictError.
    Call before writing the CV: a concurrent request waits on SQLite's write lock, then
    either becomes the writer or reads the original.
    """
    digest = hashlib.sha256(key.encode()).hexdigest()
    try:
        db.execute(
            sqlite_insert(ApplicationReceipt).values(key_digest=digest, session_id=session_id)
        )
        return None
    except IntegrityError:
        db.rollback()
    receipt = db.get(ApplicationReceipt, digest)
    if receipt is None:
        raise ApplicationConflictError("Application could not be saved. Try again.")
    original = db.get(CandidateProfile, receipt.session_id)
    upload = db.get(CandidateCV, receipt.session_id)
    if (
        original is None
        or upload is None
        or original.model_dump(exclude=_IGNORED) != profile.model_dump(exclude=_IGNORED)
        or upload.sha256 != cv.sha256
        or upload.filename != cv.filename
    ):
        raise ApplicationConflictError("Application changed. Check the form and try again.")
    return receipt.session_id
