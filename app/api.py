"""HTTP API (FastAPI). The only place where module exceptions become HTTP errors.

Run locally with `make run` (binds to 127.0.0.1 only). Candidate endpoints need no auth and
never return scores; the panel routes in app/api_panel.py need a panel sign-in.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api_candidate import router as candidate_router
from app.api_candidates import router as candidates_router
from app.api_discovery import router as discovery_router
from app.api_jobs import router as jobs_router
from app.api_panel import auth_router
from app.api_panel import router as panel_router
from app.api_review import router as review_router
from app.config import get_settings
from app.cv import MAX_CV_BYTES

# Re-exported so tests can override them as app.api.get_db etc. (they are the same functions).
from app.db import get_db, get_engine
from app.deps import get_llm, get_masker_dep, get_scoring_worker, get_store, warm_up
from app.errors import (
    AccountLockedError,
    AnswerMismatchError,
    ApplicationConflictError,
    ApplicationLimitError,
    BeaconError,
    ConfigError,
    CvIntegrityError,
    CvNotFoundError,
    CvTooLargeError,
    CvTypeError,
    EmbedderMismatchError,
    IndexNotBuiltError,
    InterviewCompleteError,
    InvalidHumanScoreError,
    JobClosedError,
    JobNotFoundError,
    LoginFailedError,
    MaskingError,
    OutdatedDatabaseError,
    PanelAuthError,
    ReportDataError,
    ReviewConflictError,
    ScoringUnavailableError,
    SearchLimitError,
    SessionNotFoundError,
    UnknownQuestionError,
)
from app.interview.scoring_worker import pending_attempts
from app.interview.service import release_interrupted_turns
from app.search_limit import ApplicationBudget, SearchBudget
from app.shortlist import router as shortlist_router

__all__ = ["app", "create_app", "get_db", "get_llm", "get_masker_dep", "get_store"]

log = logging.getLogger(__name__)

# Largest request body accepted at all: the CV plus room for the form fields. Checked from the
# Content-Length header BEFORE the body is read, so a huge upload is refused without being
# stored. An upload with no Content-Length (chunked) is refused too: browsers always send one.
MAX_BODY_BYTES = MAX_CV_BYTES + 64 * 1024

# ---- errors -> HTTP ---------------------------------------------------------------------------

_STATUS: list[tuple[type[BeaconError], int, str]] = [
    (SessionNotFoundError, 404, "session_not_found"),
    (UnknownQuestionError, 404, "question_not_found"),
    (JobNotFoundError, 404, "job_not_found"),
    (JobClosedError, 409, "job_closed"),
    (AnswerMismatchError, 409, "answer_mismatch"),
    (ApplicationConflictError, 409, "application_conflict"),
    (InterviewCompleteError, 409, "interview_complete"),
    (MaskingError, 503, "masking_unavailable"),
    (IndexNotBuiltError, 503, "index_not_built"),
    (EmbedderMismatchError, 503, "index_not_built"),
    (ConfigError, 503, "config_error"),
    (ReportDataError, 500, "report_data_error"),
    (ReviewConflictError, 409, "review_conflict"),
    (ScoringUnavailableError, 503, "scoring_unavailable"),
    (OutdatedDatabaseError, 503, "database_outdated"),
    (PanelAuthError, 401, "panel_auth_required"),
    (SearchLimitError, 429, "search_limit"),
    (ApplicationLimitError, 429, "application_limit"),
    (LoginFailedError, 401, "login_failed"),
    (AccountLockedError, 423, "account_locked"),
    (InvalidHumanScoreError, 422, "invalid_human_score"),
    (CvTooLargeError, 413, "cv_too_large"),
    (CvTypeError, 415, "cv_type"),
    (CvNotFoundError, 404, "cv_not_found"),
    (CvIntegrityError, 500, "cv_integrity"),
]


def _error(status: int, code: str, message: str) -> JSONResponse:
    """Every error body has the same shape: {"error": code, "message": text}."""
    return JSONResponse(status_code=status, content={"error": code, "message": message})


async def _beacon_error_handler(request: Request, exc: Exception) -> JSONResponse:
    for exc_type, status, code in _STATUS:
        if isinstance(exc, exc_type):
            # Our exception messages contain ids only, never candidate text.
            return _error(status, code, str(exc))
    return _unexpected(exc)


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # FastAPI's default 422 echoes the submitted values (an answer could contain PII).
    # Report only which fields were wrong.
    # An unknown key is named by the sender (it could even be a personal detail), so it is
    # reported as "unexpected field" without its name; declared fields are named.
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    fields = sorted(
        {
            ".".join(str(p) for p in e.get("loc", ())[1:]) or "body"
            for e in errors
            if e.get("type") != "extra_forbidden"
        }
    )
    parts = [f"invalid or missing field(s): {', '.join(fields)}"] if fields else []
    if any(e.get("type") == "extra_forbidden" for e in errors):
        parts.append("unexpected field(s) in the request")
    return _error(422, "invalid_request", "; ".join(parts) or "invalid request")


def _unexpected(exc: Exception) -> JSONResponse:
    # Type name only: the exception text or its cause could contain candidate text.
    log.error("unexpected error: %s", type(exc).__name__)
    return _error(500, "internal_error", "Something went wrong.")


# ---- app ----------------------------------------------------------------------------------------


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """At startup, queue every answer that was stored but not scored (the server stopped while
    it waited or was being scored), and free questions left half-submitted by an older version.

    If the database cannot be opened (e.g. it is outdated), start anyway: every request then
    gets the clear 503 from the error mapping below instead of the server not starting.
    """
    worker = get_scoring_worker()
    pending: list[tuple[int, int]] = []
    engine: Engine | None = None
    try:
        engine = get_engine()
        with Session(engine) as db:
            release_interrupted_turns(db)
            pending = pending_attempts(db)
    except BeaconError as exc:
        log.error("startup check skipped: %s", type(exc).__name__)

    try:
        # Submit in FIFO order before accepting requests. Loading still runs off-thread.
        worker.enqueue_warm_up(warm_up)
        if engine is not None and pending:
            for turn_id, attempt in pending:
                worker.enqueue(engine, get_store, get_llm, turn_id, attempt=attempt)
            log.info("queued %d answer(s) for scoring after a restart", len(pending))
        yield
    finally:
        worker.shutdown()
        get_scoring_worker.cache_clear()


def _applications_per_minute() -> int:
    """The application limit from settings; the default if the settings cannot be read (every
    request then reports the config error itself)."""
    try:
        return get_settings().applications_per_minute
    except (ConfigError, ValueError) as exc:
        log.error("settings unreadable, default application limit: %s", type(exc).__name__)
        return ApplicationBudget().limit


def create_app() -> FastAPI:
    load_dotenv()  # reads .env if present (the app may; Claude never opens it)
    app = FastAPI(title="Interview Beacon API", version="0.3.0", lifespan=_lifespan)
    app.state.search_budget = SearchBudget()
    app.state.application_budget = ApplicationBudget(_applications_per_minute())

    # Catches anything unexpected INSIDE the CORS layer (added below, so it wraps this one).
    # Without it, a crash is answered outside CORS and the browser only sees a CORS error.
    @app.middleware("http")
    async def catch_unexpected(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        try:
            return await call_next(request)
        except Exception as exc:
            return _unexpected(exc)

    # Added after catch_unexpected, so it runs first; still inside CORS, so browsers see the 413.
    @app.middleware("http")
    async def refuse_huge_bodies(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_BODY_BYTES:
            return _error(413, "cv_too_large", "the CV must be 2 MB or smaller")
        if request.method == "POST" and request.url.path == "/sessions" and not length.isdigit():
            return _error(411, "length_required", "send the application with a Content-Length")
        # A chunked body has no length to check, and would be read whole before any field limit.
        if not length.isdigit() and "transfer-encoding" in request.headers:
            return _error(411, "length_required", "send the request with a Content-Length")
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().cors_origins),
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "Authorization", "Idempotency-Key"],
    )
    app.add_exception_handler(BeaconError, _beacon_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(candidate_router)  # apply, next question, answer, resume
    app.include_router(jobs_router)  # /jobs, /jobs/{req_id}: open positions, no sign-in
    app.include_router(auth_router)  # /panel/login, /panel/logout, /panel/me
    app.include_router(panel_router)  # /sessions (list), /report, /human-scores: signed in
    app.include_router(review_router)  # review history and score retry: signed in
    app.include_router(shortlist_router)
    app.include_router(candidates_router)  # /candidates: one position, sorted by JD performance
    app.include_router(discovery_router)

    return app


app = create_app()
