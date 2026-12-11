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

from app.cv import CvFile, save_cv
from app.errors import AnswerMismatchError, InterviewCompleteError, SessionNotFoundError
from app.interview.models import (
    CandidateCV,
    CandidateProfile,
    InterviewSession,
    SessionStatus,
    Turn,
    TurnStatus,
)
from app.interview.scoring_worker import Schedule, mark_for_human, score_turn
from app.interview.selector import pick_next_question
from app.kb.schema import Role
from app.llm.client import LLMClient
from app.masking import Masker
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
    ) -> InterviewSession:
        """Create a session; with `profile` (and `cv`), save the application in the same commit.

        The profile and CV are stored for the panel only: never masked, scored, embedded or
        logged (only the session id is). The CV file is written first and removed again if the
        commit fails, so a session never points at a missing file.
        """
        session = InterviewSession(
            role=role.value,
            num_questions=num_questions,
            current_difficulty=start_difficulty,
            seed=random.SystemRandom().randrange(2**31),
        )
        self.db.add(session)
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

    def _claim(self, turn: Turn) -> None:
        """Atomically move the turn from ASKED to SCORING, so a second submit gets a 409."""
        claim = (
            update(Turn)
            .where(col(Turn.id) == turn.id, col(Turn.status) == TurnStatus.ASKED.value)
            .values(status=TurnStatus.SCORING.value)
        )
        claimed = self.db.execute(claim).rowcount == 1  # type: ignore[attr-defined]
        self.db.commit()
        if not claimed:
            raise AnswerMismatchError(f"question {turn.qid!r} was already answered")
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
        self._claim(turn)  # ASKED -> SCORING, so a second submit gets a 409
        turn.masked_answer = masked.text
        turn.mask_counts_json = json.dumps(masked.counts)
        turn.answered_at = datetime.now(UTC)
        if turn.position >= session.num_questions:
            session.status = SessionStatus.COMPLETED.value
        self.db.add_all([turn, session])
        self.db.commit()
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

    Since background scoring, a SCORING turn keeps its masked answer and is queued again at
    startup (scoring_worker.unscored_turn_ids). A SCORING turn without an answer can only
    come from a database written before that change; without this the candidate could never
    answer it (submit only accepts ASKED). Assumes one server process.
    """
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
