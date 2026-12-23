"""Candidate-side HTTP routes: apply (with the CV), get the next question, answer, resume.

Applying needs no sign-in and returns a candidate token once (app/candidate_auth.py). Every
later route needs that token as `Authorization: Bearer <token>`; without a valid one it answers
404, as for an unknown session. They never return scores, rubric ids or flags. Module
exceptions are raised as they are; app/api.py turns them into HTTP responses.
"""

from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api_jobs import JobsDep, TodayDep
from app.api_panel import CvDirDep
from app.candidate_auth import check_token, issue_token
from app.cv import MAX_CV_BYTES, check_cv
from app.db import get_db
from app.deps import get_llm, get_masker_dep, get_scoring_worker, get_store
from app.interview.models import CandidateProfile, InterviewSession, SessionStatus, Turn
from app.interview.scoring_worker import Schedule
from app.interview.service import InterviewService
from app.jobs import CandidateIn
from app.kb.schema import Role
from app.llm.client import LLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore

MAX_ANSWER_CHARS = 5000
# The application JSON: a few short fields plus a message of up to 2000 characters.
MAX_APPLICATION_CHARS = 5000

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


class StartOut(SessionOut):
    """Returned once, on applying. The browser keeps the token in memory only."""

    candidate_token: str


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
# get_store, get_masker_dep and get_llm live in app/deps.py (shared with the eval scripts).


def get_schedule(
    db: Annotated[Session, Depends(get_db)],
    store: Annotated[VectorStore, Depends(get_store)],
    llm: Annotated[LLMClient, Depends(get_llm)],
) -> Schedule | None:
    """Background scoring with this request's database, store and LLM. Tests that need the
    scores at once override this with None, which scores inline before the request returns."""
    worker = get_scoring_worker()
    engine = cast(Engine, db.get_bind())
    return lambda turn_id: worker.enqueue(engine, lambda: store, lambda: llm, turn_id)


def get_service(
    db: Annotated[Session, Depends(get_db)],
    store: Annotated[VectorStore, Depends(get_store)],
    masker: Annotated[Masker, Depends(get_masker_dep)],
    llm: Annotated[LLMClient, Depends(get_llm)],
    schedule: Annotated[Schedule | None, Depends(get_schedule)],
) -> InterviewService:
    return InterviewService(db, store, masker, llm, schedule)


ServiceDep = Annotated[InterviewService, Depends(get_service)]

# auto_error=False: a missing header must give our 404, not FastAPI's 403, so it looks the same
# as a wrong token or an unknown session.
_bearer = HTTPBearer(auto_error=False)


def require_candidate(
    session_id: str,
    db: Annotated[Session, Depends(get_db)],
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> InterviewSession:
    """The session named in the path, if the request carries its candidate token."""
    return check_token(db, session_id, creds.credentials if creds else None)


CandidateDep = Annotated[InterviewSession, Depends(require_candidate)]


def _parse_application(raw: str) -> StartSessionRequest:
    """The application arrives as a JSON text field next to the CV file. Validate it with the
    same model as before; on failure raise the normal 422 (field names only, no values)."""
    try:
        return StartSessionRequest.model_validate_json(raw)
    except ValidationError as exc:
        raise RequestValidationError(
            # Keep only type, place and message: `input` and `ctx` could hold submitted values.
            [
                {"type": e["type"], "loc": ("body", "application", *e["loc"]), "msg": e["msg"]}
                for e in exc.errors()
            ]
        ) from None


def _question_out(turn: Turn, total: int) -> QuestionOut:
    return QuestionOut(
        position=turn.position,
        total=total,
        qid=turn.qid,
        question=turn.question,
        topic=turn.topic,
        difficulty=turn.difficulty,
    )


# ---- routes -----------------------------------------------------------------------------------

router = APIRouter(tags=["candidate"])


@router.post(
    "/sessions",
    status_code=201,
    responses={
        404: {"description": "No such position"},
        409: {"description": "The position is closed"},
        429: {"description": "Too many applications this minute; try again shortly"},
        413: {"description": "The CV is over 2 MB"},
        415: {"description": "The CV is not a real PDF or Word (.docx) file"},
        422: {"description": "The application is missing or invalid"},
    },
)
def start_session(
    request: Request,
    response: Response,
    application: Annotated[
        str,
        Form(
            max_length=MAX_APPLICATION_CHARS,
            description='JSON: {"req_id": "...", "candidate": {first_name, last_name, '
            "email, phone, experience, message}}",
        ),
    ],
    cv: Annotated[UploadFile, File(description="The CV: PDF or Word (.docx), up to 2 MB")],
    service: ServiceDep,
    jobs: JobsDep,
    on: TodayDep,
    cv_dir: CvDirDep,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(
            pattern=r"^(?i:[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12})$"
        ),
    ] = None,
) -> StartOut:
    """Multipart: `application` is the StartSessionRequest JSON, `cv` the CV file.
    Everything is checked before anything is stored, so a bad CV creates no session.
    Only an application that passes those checks counts toward the server's
    applications-per-minute limit; over it, nothing is stored (429). The limit is per server
    process, so it assumes one worker, and junk requests are not counted against real ones.
    A replay with the same Idempotency-Key returns the same session with a fresh token, which
    replaces the earlier one (that response never reached the browser)."""
    response.headers["Cache-Control"] = "no-store"  # the body carries the candidate token
    body = _parse_application(application)
    job = jobs.get_open(body.req_id, on)  # unknown -> 404, past apply_before -> 409
    # Read one byte past the limit, so "too big" can be told apart from "exactly 2 MB".
    # (A sync route may use cv.file directly; Starlette closes the upload after the request.)
    checked = check_cv(cv.file.read(MAX_CV_BYTES + 1), cv.filename)  # 413 / 415
    request.app.state.application_budget.consume()  # 429 when the server is flooded
    profile = CandidateProfile(
        session_id="",  # set by start_session, in the same commit as the session
        req_id=job.req_id,
        job_title=job.title,
        **body.candidate.model_dump(),
    )
    s = service.start_session(
        job.role,
        job.num_questions,
        profile=profile,
        cv=checked,
        cv_dir=cv_dir,
        # A UUID is case-insensitive: one key in either case is one application.
        idempotency_key=idempotency_key.lower() if idempotency_key else None,
    )
    # A second small commit: if it fails, the client sees a 5xx and retries; with an
    # Idempotency-Key (the web app always sends one) the retry gets this same session back.
    token = issue_token(db, s)  # `db` is the service's session: one per request
    return StartOut(
        session_id=s.id,
        role=Role(s.role),
        num_questions=s.num_questions,
        status=s.status,
        candidate_token=token,
    )


# The token check runs as a route dependency: its value is not needed, only its 404.
@router.get("/sessions/{session_id}/next", dependencies=[Depends(require_candidate)])
def next_question(session_id: str, service: ServiceDep) -> NextQuestionOut:
    turn = service.next_question(session_id)
    if turn is None:
        return NextQuestionOut(done=True)
    total = service.get_session(session_id).num_questions
    return NextQuestionOut(done=False, question=_question_out(turn, total))


@router.post("/sessions/{session_id}/answers", dependencies=[Depends(require_candidate)])
def submit_answer(session_id: str, body: AnswerRequest, service: ServiceDep) -> AnswerOut:
    turn = service.submit_answer(session_id, body.qid, body.answer)
    complete = service.get_session(session_id).status == SessionStatus.COMPLETED.value
    return AnswerOut(position=turn.position, session_complete=complete)


@router.get("/sessions/{session_id}")
def get_session(session: CandidateDep) -> SessionOut:
    """Candidate-safe session info (no scores), so the Interview screen can resume."""
    return SessionOut(
        session_id=session.id,
        role=Role(session.role),
        num_questions=session.num_questions,
        status=session.status,
    )
