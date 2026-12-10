"""HTTP API (FastAPI). The only place where module exceptions become HTTP errors.

Run locally with `make run` (binds to 127.0.0.1 only). Candidate endpoints need no auth and
never return scores; the panel routes in app/api_panel.py need a panel sign-in.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlmodel import Session

from app.api_jobs import JobsDep, TodayDep
from app.api_jobs import router as jobs_router
from app.api_panel import auth_router
from app.api_panel import router as panel_router
from app.config import Settings, get_settings
from app.db import get_db
from app.errors import (
    AccountLockedError,
    AnswerMismatchError,
    BeaconError,
    ConfigError,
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
    SessionNotFoundError,
    UnknownQuestionError,
)
from app.interview.models import CandidateProfile, InterviewSession, SessionStatus, Turn
from app.interview.service import InterviewService
from app.jobs import CandidateIn
from app.kb.loader import load_bank
from app.kb.schema import Role
from app.llm.client import LLMClient, OllamaClient
from app.masking import Masker, bank_words, get_masker
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)

MAX_ANSWER_CHARS = 5000

# ---- request / response models --------------------------------------------------------------


class StartSessionRequest(BaseModel):
    """Apply for an open position and start its technical round. The role and the number of
    questions come from the position, not from the candidate."""

    model_config = ConfigDict(extra="forbid")

    req_id: str = Field(min_length=1, max_length=20)
    candidate: CandidateIn


class SessionOut(BaseModel):
    session_id: str
    role: Role
    num_questions: int
    status: SessionStatus


class QuestionOut(BaseModel):
    position: int
    total: int
    qid: str
    question: str
    topic: str
    difficulty: int


class NextQuestionOut(BaseModel):
    done: bool
    question: QuestionOut | None = None


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qid: str = Field(min_length=1, max_length=64)
    # strip_whitespace: an answer of only spaces counts as empty and is rejected
    answer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ANSWER_CHARS)
    ]


class AnswerOut(BaseModel):
    """Deliberately no scores: the candidate-facing screen must not show them."""

    received: Literal[True] = True
    position: int
    session_complete: bool


# ---- dependencies (overridden in tests) -----------------------------------------------------


@lru_cache(maxsize=1)
def get_store() -> VectorStore:
    s = get_settings()
    return VectorStore(s.chroma_dir, SentenceTransformerEmbedder(s.embed_model), s.collection_name)


@lru_cache(maxsize=1)
def get_masker_dep() -> Masker:
    s: Settings = get_settings()
    bank = load_bank(s.bank_path)
    texts = [
        text
        for q in bank.questions
        for text in (q.question, q.reference_answer, *(r.criterion for r in q.rubric))
    ]
    return get_masker(s.colleges_path, s.tech_terms_path, tuple(bank_words(texts)), s.spacy_model)


@lru_cache(maxsize=1)
def get_llm() -> LLMClient:
    s = get_settings()
    return OllamaClient(s.ollama_host, s.ollama_model, s.ollama_timeout_s)


def get_service(
    db: Annotated[Session, Depends(get_db)],
    store: Annotated[VectorStore, Depends(get_store)],
    masker: Annotated[Masker, Depends(get_masker_dep)],
    llm: Annotated[LLMClient, Depends(get_llm)],
) -> InterviewService:
    return InterviewService(db, store, masker, llm)


ServiceDep = Annotated[InterviewService, Depends(get_service)]

# ---- errors -> HTTP ---------------------------------------------------------------------------

_STATUS: list[tuple[type[BeaconError], int, str]] = [
    (SessionNotFoundError, 404, "session_not_found"),
    (UnknownQuestionError, 404, "question_not_found"),
    (JobNotFoundError, 404, "job_not_found"),
    (JobClosedError, 409, "job_closed"),
    (AnswerMismatchError, 409, "answer_mismatch"),
    (InterviewCompleteError, 409, "interview_complete"),
    (MaskingError, 503, "masking_unavailable"),
    (IndexNotBuiltError, 503, "index_not_built"),
    (EmbedderMismatchError, 503, "index_not_built"),
    (ConfigError, 503, "config_error"),
    (ReportDataError, 500, "report_data_error"),
    (OutdatedDatabaseError, 503, "database_outdated"),
    (PanelAuthError, 401, "panel_auth_required"),
    (LoginFailedError, 401, "login_failed"),
    (AccountLockedError, 423, "account_locked"),
    (InvalidHumanScoreError, 422, "invalid_human_score"),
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
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    fields = sorted({".".join(str(p) for p in e.get("loc", ())[1:]) or "body" for e in errors})
    return _error(422, "invalid_request", f"invalid or missing field(s): {', '.join(fields)}")


def _unexpected(exc: Exception) -> JSONResponse:
    # Type name only: the exception text or its cause could contain candidate text.
    log.error("unexpected error: %s", type(exc).__name__)
    return _error(500, "internal_error", "Something went wrong.")


# ---- app ----------------------------------------------------------------------------------------


def _session_out(db: Session, session_id: str) -> SessionOut:
    s = db.get(InterviewSession, session_id)
    if s is None:
        raise SessionNotFoundError(f"no session {session_id!r}")
    return SessionOut(
        session_id=s.id, role=Role(s.role), num_questions=s.num_questions, status=s.status
    )


def _question_out(turn: Turn, total: int) -> QuestionOut:
    return QuestionOut(
        position=turn.position,
        total=total,
        qid=turn.qid,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty,
    )


def create_app() -> FastAPI:
    load_dotenv()  # reads .env if present (the app may; Claude never opens it)
    app = FastAPI(title="Interview Beacon API", version="0.2.0")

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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().cors_origins),
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "Authorization"],
    )
    app.add_exception_handler(BeaconError, _beacon_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/sessions", status_code=201)
    def start_session(
        body: StartSessionRequest, service: ServiceDep, jobs: JobsDep, on: TodayDep
    ) -> SessionOut:
        job = jobs.get_open(body.req_id, on)  # unknown -> 404, past apply_before -> 409
        profile = CandidateProfile(
            session_id="",  # set by start_session, in the same commit as the session
            req_id=job.req_id,
            job_title=job.title,
            **body.candidate.model_dump(),
        )
        s = service.start_session(job.role, job.num_questions, profile=profile)
        return SessionOut(
            session_id=s.id, role=Role(s.role), num_questions=s.num_questions, status=s.status
        )

    @app.get("/sessions/{session_id}/next")
    def next_question(session_id: str, service: ServiceDep) -> NextQuestionOut:
        turn = service.next_question(session_id)
        if turn is None:
            return NextQuestionOut(done=True)
        total = service.get_session(session_id).num_questions
        return NextQuestionOut(done=False, question=_question_out(turn, total))

    @app.post("/sessions/{session_id}/answers")
    def submit_answer(session_id: str, body: AnswerRequest, service: ServiceDep) -> AnswerOut:
        turn = service.submit_answer(session_id, body.qid, body.answer)
        complete = service.get_session(session_id).status == SessionStatus.COMPLETED.value
        return AnswerOut(position=turn.position, session_complete=complete)

    @app.get("/sessions/{session_id}")
    def get_session(session_id: str, db: Annotated[Session, Depends(get_db)]) -> SessionOut:
        """Candidate-safe session info (no scores), so the Interview screen can resume."""
        return _session_out(db, session_id)

    app.include_router(jobs_router)  # /jobs, /jobs/{req_id}: open positions, no sign-in
    app.include_router(auth_router)  # /panel/login, /panel/logout, /panel/me
    app.include_router(panel_router)  # /sessions (list), /report, /human-scores: signed in

    return app


app = create_app()
