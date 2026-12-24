"""The interview flow: start -> next question -> submit answer -> ... -> report.

submit_answer is where the hard rules meet:
  1. mask the answer (fail closed: on error nothing is stored or sent);
  2. store only the MASKED answer, with status SCORING, and return at once;
  3. score it against the retrieved rubric (retry once, else human review) and ground every
     score, in the background worker (app/interview/scoring_worker.py), or inline when no
     worker is given (tests, scripts).
"""

from __future__ import annotations

import contextlib
import json
import logging
import random
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.candidate_auth import attach_token
from app.cv import CvFile, save_cv
from app.errors import (
    AnswerMismatchError,
    IndexNotBuiltError,
    InterviewCompleteError,
    SessionNotFoundError,
    UnknownQuestionError,
)
from app.interview.applications import reserve_or_replay
from app.interview.models import (
    CandidateCV,
    CandidateProfile,
    InterviewSession,
    SessionStatus,
    Turn,
    TurnStatus,
)
from app.interview.scoring_worker import (
    Schedule,
    mark_for_human,
    rubric_snapshot,
    score_turn,
)
from app.interview.selector import pick_next_question
from app.kb.schema import Role
from app.llm.client import LLMClient
from app.masking import Masker
from app.retrieval.retriever import get_rubric
from app.retrieval.store import VectorStore

log = logging.getLogger(__name__)

# The current, unanswered question. A SCORING turn is answered (its masked answer is stored),
# so the candidate gets the next question while it is scored.
_OPEN = {TurnStatus.ASKED.value}


class InterviewService:
    def __init__(
        self,
        db: Session,
        store: VectorStore,
        masker: Masker,
        llm: LLMClient,
        schedule: Schedule | None = None,
    ) -> None:
        self.db = db
        self.store = store
        self.masker = masker
        self.llm = llm
        self.schedule = schedule  # background scoring; None scores inline before returning

    # ---- helpers --------------------------------------------------------------------------

    def get_session(self, session_id: str) -> InterviewSession:
        session = self.db.get(InterviewSession, session_id)
        if session is None:
            raise SessionNotFoundError(f"no session {session_id!r}")
        return session

    def _turns(self, session_id: str) -> list[Turn]:
        statement = select(Turn).where(Turn.session_id == session_id).order_by(Turn.position)
        return list(self.db.exec(statement))

    # ---- flow -----------------------------------------------------------------------------

    def start_session(
        self,
        role: Role,
        num_questions: int,
        start_difficulty: int = 2,
        profile: CandidateProfile | None = None,
        cv: CvFile | None = None,
        cv_dir: Path | None = None,
        idempotency_key: str | None = None,
        candidate_token: str | None = None,
    ) -> InterviewSession:
        """Create a session; with `profile` (and `cv`), save the application in the same commit.

        Application start stores the profile and CV without parsing them. Panel discovery
        can later retrieve masked CV passages. The CV file is written first and removed if the
        commit fails, so a session never points at a missing file.
        """
        session = InterviewSession(
            role=role.value,
            num_questions=num_questions,
            current_difficulty=start_difficulty,
            seed=random.SystemRandom().randrange(2**31),
        )
        if candidate_token is not None:
            attach_token(session, candidate_token)
        self.db.add(session)
        if idempotency_key is not None:
            if profile is None or cv is None:
                raise ValueError("a retry key requires an application and CV")
            self.db.flush()  # the session row must exist before the receipt points at it
            earlier = reserve_or_replay(self.db, session.id, idempotency_key, profile, cv)
            if earlier is not None:  # the same application, sent again: answer with it
                original = self.get_session(earlier)
                if candidate_token is not None:
                    attach_token(original, candidate_token, replay=True)
                    self.db.commit()
                    self.db.refresh(original)
                return original
        if profile is not None:
            profile.session_id = session.id
            self.db.add(profile)
        cv_file = None
        if cv is not None:
            if cv_dir is None:
                raise ValueError("cv_dir is required with a cv")
            cv_file = save_cv(cv_dir, session.id, cv)
            self.db.add(
                CandidateCV(
                    session_id=session.id,
                    filename=cv.filename,
                    kind=cv.kind,
                    size=cv.size,
                    sha256=cv.sha256,
                )
            )
        try:
            self.db.commit()
        except Exception:
            if cv_file is not None:
                # Best effort: a failed clean-up must not hide the real error.
                with contextlib.suppress(OSError):
                    cv_file.unlink(missing_ok=True)
            raise
        self.db.refresh(session)
        log.info("session %s started: role=%s n=%d", session.id, role.value, num_questions)
        return session

    def next_question(self, session_id: str) -> Turn | None:
        """The open question (asking it again if unanswered), a new one, or None when done."""
        session = self.get_session(session_id)
        turns = self._turns(session_id)
        open_turn = next((t for t in turns if t.status in _OPEN), None)
        if open_turn is not None:
            return open_turn
        if session.status == SessionStatus.COMPLETED.value:
            return None

        rng = random.Random(session.seed + len(turns))  # reproducible per position
        hit = None
        if len(turns) < session.num_questions:
            hit = pick_next_question(
                self.store,
                role=session.role,
                target_difficulty=session.current_difficulty,
                asked_ids={t.qid for t in turns},
                covered_topics={t.topic for t in turns},
                rng=rng,
            )
        if hit is None:  # planned number reached, or the bank ran out for this role
            session.status = SessionStatus.COMPLETED.value
            self.db.add(session)
            self.db.commit()
            return None

        turn = Turn(
            session_id=session_id,
            position=len(turns) + 1,
            qid=hit.qid,
            question=hit.question,
            topic=hit.topic,
            difficulty=hit.difficulty,
            rubric_json=self._snapshot(hit.qid),
        )
        self.db.add(turn)
        try:
            self.db.commit()
        except IntegrityError:  # a parallel request added this position first: reuse it
            self.db.rollback()
            winner = next((t for t in self._turns(session_id) if t.status in _OPEN), None)
            # None only if the winner was answered in between: ask again from the top.
            return winner if winner is not None else self.next_question(session_id)
        self.db.refresh(turn)
        log.info("session %s asked %s (position %d)", session_id, hit.qid, turn.position)
        return turn

    def _snapshot(self, qid: str) -> str:
        """The question's rubric as asked. Fails closed: a question whose rubric cannot be
        read now is not asked, so it can never be scored against a later bank edit (P02)."""
        try:
            return rubric_snapshot(get_rubric(self.store, qid))
        except UnknownQuestionError as exc:  # index out of step with the bank: rebuild it
            raise IndexNotBuiltError(f"no rubric for {qid}; run make ingest") from exc

    def _store_answer(
        self, turn: Turn, session: InterviewSession, masked_text: str, counts: dict[str, int]
    ) -> None:
        """In ONE transaction: move the turn from ASKED to SCORING together with its masked
        answer (and complete the session after the last question). The UPDATE only matches an
        ASKED turn, so a second submit gets a 409, and a failed commit leaves the question
        open to answer again (never a SCORING turn without an answer)."""
        claim = (
            update(Turn)
            .where(col(Turn.id) == turn.id, col(Turn.status) == TurnStatus.ASKED.value)
            .values(
                status=TurnStatus.SCORING.value,
                masked_answer=masked_text,
                mask_counts_json=json.dumps(counts),
                answered_at=datetime.now(UTC),
            )
        )
        try:
            claimed = self.db.execute(claim).rowcount == 1  # type: ignore[attr-defined]
            if not claimed:
                self.db.rollback()
                raise AnswerMismatchError(f"question {turn.qid!r} was already answered")
            if turn.position >= session.num_questions:
                session.status = SessionStatus.COMPLETED.value
                self.db.add(session)
            self.db.commit()
        except AnswerMismatchError:
            raise
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(turn)

    def submit_answer(self, session_id: str, qid: str, answer: str) -> Turn:
        session = self.get_session(session_id)
        if session.status == SessionStatus.COMPLETED.value:
            raise InterviewCompleteError(f"session {session_id!r} is already complete")
        turn = next(
            (t for t in self._turns(session_id) if t.status == TurnStatus.ASKED.value), None
        )
        if turn is None or turn.qid != qid:
            raise AnswerMismatchError(f"question {qid!r} is not the open question")

        masked = self.masker.mask(answer)  # raises MaskingError -> nothing stored or sent
        self._store_answer(turn, session, masked.text, masked.counts)
        log.info("session %s received %s; scoring queued", session_id, turn.qid)

        if turn.id is None:  # cannot happen for a stored row; keeps the type checker honest
            raise AnswerMismatchError(f"question {qid!r} was not stored")
        if self.schedule is not None:
            try:
                self.schedule(turn.id)
            except Exception as exc:  # e.g. the worker was shut down; never strand the answer
                log.error("could not queue turn %s: %s", turn.id, type(exc).__name__)
                mark_for_human(self.db, turn.id, "scoring unavailable; score by hand")
        else:
            score_turn(self.db, self.store, self.llm, turn.id)
        self.db.refresh(turn)
        return turn


def release_interrupted_turns(db: Session) -> int:
    """Put SCORING turns that have NO stored answer back to ASKED. Called once at startup.

    A SCORING turn keeps its masked answer and is queued again at startup
    (scoring_worker.unscored_turn_ids). Submit writes the status and the answer in one
    transaction, so a SCORING turn without an answer only comes from a database written by an
    older version; without this the candidate could never answer it (submit only accepts
    ASKED). Assumes one server process.
    """
    interrupted = select(Turn.session_id).where(
        col(Turn.status) == TurnStatus.SCORING.value, col(Turn.masked_answer).is_(None)
    )
    db.execute(
        update(InterviewSession)
        .where(col(InterviewSession.id).in_(interrupted))
        .values(status=SessionStatus.ACTIVE.value)
        .execution_options(synchronize_session="fetch")
    )
    result = db.execute(
        update(Turn)
        .where(col(Turn.status) == TurnStatus.SCORING.value, col(Turn.masked_answer).is_(None))
        .values(status=TurnStatus.ASKED.value)
    )
    db.commit()
    released = int(result.rowcount)  # type: ignore[attr-defined]
    if released:
        log.warning("released %d turn(s) interrupted while scoring", released)
    return released
