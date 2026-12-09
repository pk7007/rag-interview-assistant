"""HTTP API (FastAPI). The only place where module exceptions become HTTP errors.

Run locally with `make run` (binds to 127.0.0.1 only: single-user prototype, no auth).
The candidate-facing endpoints never return scores; scores appear only in the report.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import Settings, get_settings
from app.errors import (
    AnswerMismatchError,
    BeaconError,
    EmbedderMismatchError,
    IndexNotBuiltError,
    InterviewCompleteError,
    MaskingError,
    SessionNotFoundError,
    UnknownQuestionError,
)
from app.interview.models import SessionStatus, Turn
from app.interview.service import InterviewService
from app.kb.loader import load_bank
from app.kb.schema import Role
from app.llm.client import LLMClient, OllamaClient
from app.masking import Masker, bank_words, get_masker
from app.report import SessionReport
from app.retrieval.embedder import SentenceTransformerEmbedder
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)

MAX_ANSWER_CHARS = 5000

# ---- request / response models --------------------------------------------------------------


class StartSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role
    num_questions: int = Field(default=5, ge=1, le=10)
    start_difficulty: int = Field(default=2, ge=1, le=3)


class SessionOut(BaseModel):
    session_id: str
    role: Role
    num_questions: int
    status: str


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
    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)


class AnswerOut(BaseModel):
    """Deliberately no scores: the candidate-facing screen must not show them."""

    received: Literal[True] = True
    position: int
    session_complete: bool


# ---- dependencies (overridden in tests) -----------------------------------------------------


@lru_cache(maxsize=1)
def _engine(db_url: str) -> Engine:
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return engine


def get_db() -> Iterator[Session]:
    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    with Session(_engine(f"sqlite:///{settings.db_path}")) as session:
        yield session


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
    (AnswerMismatchError, 409, "answer_mismatch"),
    (InterviewCompleteError, 409, "interview_complete"),
    (MaskingError, 503, "masking_unavailable"),
    (IndexNotBuiltError, 503, "index_not_built"),
    (EmbedderMismatchError, 503, "index_not_built"),
]


async def _beacon_error_handler(request: Request, exc: Exception) -> JSONResponse:
    for exc_type, status, code in _STATUS:
        if isinstance(exc, exc_type):
            # Our exception messages contain ids only, never candidate text.
            return JSONResponse(status_code=status, content={"error": code, "message": str(exc)})
    log.exception("unexpected app error")
    return JSONResponse(
        status_code=500, content={"error": "internal_error", "message": "Something went wrong."}
    )


# ---- app ----------------------------------------------------------------------------------------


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.add_exception_handler(BeaconError, _beacon_error_handler)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/sessions", status_code=201)
    def start_session(body: StartSessionRequest, service: ServiceDep) -> SessionOut:
        s = service.start_session(body.role, body.num_questions, body.start_difficulty)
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

    @app.get("/sessions/{session_id}/report")
    def report(session_id: str, service: ServiceDep) -> SessionReport:
        return service.report(session_id)

    return app


app = create_app()
