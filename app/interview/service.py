"""The interview flow: start -> next question -> submit answer -> ... -> report.

submit_answer is where the hard rules meet:
  1. mask the answer (fail closed: on error nothing is stored or sent);
  2. score the MASKED answer against the retrieved rubric (retry once, else human review);
  3. ground every score (rubric id retrieved + quotes in the masked answer);
  4. store only the masked answer and the grounded scores.
"""

from __future__ import annotations

import json
import logging
import random
from datetime import UTC, datetime
from statistics import mean

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.errors import AnswerMismatchError, InterviewCompleteError, SessionNotFoundError
from app.interview.models import (
    CandidateProfile,
    InterviewSession,
    SessionStatus,
    Turn,
    TurnStatus,
)
from app.interview.panel import session_report
from app.interview.selector import next_difficulty, pick_next_question
from app.kb.schema import Role
from app.llm.client import LLMClient
from app.masking import Masker
from app.report import SessionReport
from app.retrieval.retriever import get_rubric
from app.retrieval.store import VectorStore
from app.scoring.grounding import check_grounding
from app.scoring.scorer import ScoreReply, score_answer

log = logging.getLogger(__name__)

_OPEN = {TurnStatus.ASKED.value, TurnStatus.SCORING.value}  # the current, unfinished question


class InterviewService:
    def __init__(self, db: Session, store: VectorStore, masker: Masker, llm: LLMClient) -> None:
        self.db = db
        self.store = store
        self.masker = masker
        self.llm = llm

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
    ) -> InterviewSession:
        """Create a session; with `profile`, save the application form in the same commit.

        The profile is stored for the panel only: it is never masked, scored, embedded or
        logged (only the session id is).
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
        self.db.commit()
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
            return next(t for t in self._turns(session_id) if t.status in _OPEN)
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
        self._claim(turn)
        try:
            rubric = get_rubric(self.store, turn.qid)
            result = score_answer(self.llm, turn.question, rubric, masked)
        except Exception:  # put the question back so the candidate can resubmit
            turn.status = TurnStatus.ASKED.value
            self.db.add(turn)
            self.db.commit()
            raise

        reason = None
        if result.reply is None:
            reason = f"scoring failed after {result.attempts} attempts: {result.error}"
            # Every rubric item is then MISSING, so the panel still sees the full rubric to score.
            items = check_grounding(ScoreReply(items=[]), rubric, masked.text)
        else:
            items = check_grounding(result.reply, rubric, masked.text)
            flagged = [i.rubric_id for i in items if not i.accepted]
            if flagged:
                reason = f"{len(flagged)} rubric item(s) flagged by the grounding check"
        # A question score only when every rubric item is grounded. A partial mean would
        # be biased (and would steer the next question's difficulty), so leave it to a human.
        fully_grounded = bool(items) and reason is None

        turn.masked_answer = masked.text
        turn.mask_counts_json = json.dumps(masked.counts)
        turn.grounded_items_json = json.dumps([i.model_dump(mode="json") for i in items])
        scores = [i.score for i in items if i.score is not None]
        turn.question_score = round(mean(scores), 2) if fully_grounded and scores else None
        turn.needs_human_review = reason is not None
        turn.review_reason = reason
        turn.status = TurnStatus.ANSWERED.value
        turn.answered_at = datetime.now(UTC)
        session.current_difficulty = next_difficulty(
            session.current_difficulty, turn.question_score
        )
        if turn.position >= session.num_questions:
            session.status = SessionStatus.COMPLETED.value
        self.db.add_all([turn, session])
        self.db.commit()
        self.db.refresh(turn)
        log.info(
            "session %s answered %s: score=%s review=%s",
            session_id,
            turn.qid,
            turn.question_score,
            turn.needs_human_review,
        )
        return turn

    def report(self, session_id: str) -> SessionReport:
        return session_report(self.db, session_id)
