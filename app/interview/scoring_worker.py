"""Score answers in the background, so the candidate gets the next question at once.

Why: scoring is one or two Ollama calls on the CPU (about 20-45 s). Submitting an answer used
to wait for it. Now submit masks the answer, stores the MASKED text with status SCORING, and
hands the turn id to one worker thread. The candidate moves on; the panel report shows
"scoring" until the worker stores the grounded scores.

Why one thread: a second job would only compete with the first for the same CPU and model.

The hard rules are unchanged: the worker reads the masked answer only (the raw one is never
stored), scoring still retries once and then marks needs_human_review, and grounding is the
same grade_answer used by the eval. A failed database write can leave a job pending.
After a restart, SCORING turns are queued
again (see app/api.py).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from datetime import UTC, datetime
from statistics import mean

from sqlalchemy import update
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from app.config import get_settings
from app.interview.models import InterviewSession, Turn, TurnStatus
from app.interview.selector import next_difficulty
from app.kb.loader import load_bank
from app.llm.client import LLMClient
from app.masking import MaskedText
from app.retrieval.retriever import RetrievedRubric, get_rubric
from app.retrieval.store import VectorStore
from app.scoring.grading import grade_answer
from app.scoring.grounding import GroundedItem, Status

log = logging.getLogger(__name__)

# Called with a turn id once its masked answer is stored. None means "score inline".
Schedule = Callable[[int], None]
# The question store, or a function that returns it: a turn with a rubric snapshot is scored
# without touching the store (so scoring still works while the index is being rebuilt).
StoreSource = VectorStore | Callable[[], VectorStore]


class RubricMismatchError(Exception):
    """The rubric on hand does not belong to the question this turn asked."""


def rubric_snapshot(rubric: RetrievedRubric) -> str:
    """The rubric as JSON, stored on the turn when the question is asked."""
    return rubric.model_dump_json()


def _validated_snapshot(turn: Turn) -> RetrievedRubric:
    rubric = RetrievedRubric.model_validate_json(turn.rubric_json or "")
    if rubric.qid != turn.qid or any(item.qid != turn.qid for item in rubric.items):
        raise RubricMismatchError(f"snapshot is for another question (turn {turn.id})")
    if not rubric.items or len(rubric.ids) != len(rubric.items):
        raise RubricMismatchError(f"empty or duplicate criteria (turn {turn.id})")
    return rubric


def _rubric_for(turn: Turn, store: StoreSource) -> RetrievedRubric:
    """The rubric this turn's question was asked with.

    New turns carry a snapshot taken when the question was asked, so a later bank edit can
    never swap in a different rubric. Older turns (no snapshot) fall back to the store, and
    only if the bank still has the same question text."""
    if turn.rubric_json:
        return _with_reference(turn, _validated_snapshot(turn))
    bank = load_bank(get_settings().bank_path)
    if not any(q.id == turn.qid and q.question == turn.question for q in bank.questions):
        raise RubricMismatchError(f"question changed in the bank since turn {turn.id}")
    return get_rubric(store() if callable(store) else store, turn.qid)


def _with_reference(turn: Turn, rubric: RetrievedRubric) -> RetrievedRubric:
    """Snapshots stored before reference answers were kept have none. Take it from the bank
    only while the bank still has the same question text and the same rubric ids; otherwise
    the scorer works from the rubric alone (as it did before), rather than against a model
    answer written for a different question."""
    if rubric.reference_answer is not None:
        return rubric
    bank = load_bank(get_settings().bank_path)
    question = next(
        (q for q in bank.questions if q.id == turn.qid and q.question == turn.question), None
    )
    if question is None or {r.id for r in question.rubric} != set(rubric.ids):
        log.info("turn %s: old rubric snapshot, bank changed; scoring without reference", turn.id)
        return rubric
    return rubric.model_copy(update={"reference_answer": question.reference_answer})


def score_turn(db: Session, store: StoreSource, llm: LLMClient, turn_id: int) -> Turn | None:
    """Score one SCORING turn and store the result. Returns None if there is nothing to do
    (unknown id, already scored, or a newer "score again" attempt took over)."""
    turn = db.get(Turn, turn_id)
    if turn is None or turn.status != TurnStatus.SCORING.value or turn.masked_answer is None:
        return None
    attempt = turn.scoring_attempt
    try:
        counts = json.loads(turn.mask_counts_json or "{}")
        masked = MaskedText(text=turn.masked_answer, counts=counts)
        rubric = _rubric_for(turn, store)
        graded = grade_answer(llm, turn.question, rubric, masked)
    except Exception as exc:  # attempt to release the turn; a person scores it instead
        log.warning("scoring turn %s failed: %s", turn_id, type(exc).__name__)
        return _finish_for_review(db, turn, "scoring error; score by hand", attempt)

    # A question score only when every rubric item is grounded. A partial mean would be biased
    # (and would steer the next question's difficulty), so leave it to a human.
    scores = [i.score for i in graded.items if i.score is not None]
    score = round(mean(scores), 2) if graded.fully_grounded and scores else None
    items_json = json.dumps([i.model_dump(mode="json") for i in graded.items])
    return _finish(db, turn, items_json, score, graded.reason, attempt)


def _finish(
    db: Session,
    turn: Turn,
    items_json: str,
    score: float | None,
    reason: str | None,
    attempt: int,
) -> Turn | None:
    """Store the result only if this job still owns the turn: status SCORING and the same
    attempt number (compare-and-set). A second job for the same attempt, or an old job that
    finishes after a "score again", changes nothing."""
    turn_id = turn.id
    stored = db.execute(
        update(Turn)
        .where(
            col(Turn.id) == turn_id,
            col(Turn.status) == TurnStatus.SCORING.value,
            col(Turn.scoring_attempt) == attempt,
        )
        .values(
            grounded_items_json=items_json,
            question_score=score,
            needs_human_review=reason is not None,
            review_reason=reason,
            status=TurnStatus.ANSWERED.value,
            answered_at=turn.answered_at or datetime.now(UTC),
        )
    ).rowcount  # type: ignore[attr-defined]
    if stored != 1:
        db.rollback()
        log.info("turn %s: result of attempt %s not stored (superseded)", turn_id, attempt)
        return None
    session = db.get(InterviewSession, turn.session_id)
    if session is not None and attempt == 0:
        # Adapt difficulty from the latest finished score (first scoring only, never on a
        # later "score again"). With background scoring this lags by one question.
        session.current_difficulty = next_difficulty(session.current_difficulty, score)
        db.add(session)
    db.commit()
    db.refresh(turn)
    log.info(
        "session %s scored %s: score=%s review=%s",
        turn.session_id,
        turn.qid,
        turn.question_score,
        turn.needs_human_review,
    )
    return turn


def _review_items(turn: Turn) -> list[GroundedItem]:
    """Unscored rubric rows for a person to fill in: from the snapshot, else from the bank
    (only if the bank still has the same question)."""
    if turn.rubric_json:
        rubric = _validated_snapshot(turn)
        pairs = [(r.id, r.criterion) for r in rubric.items]
    else:
        bank = load_bank(get_settings().bank_path)
        question = next(
            q for q in bank.questions if q.id == turn.qid and q.question == turn.question
        )
        pairs = [(r.id, r.criterion) for r in question.rubric]
    return [
        GroundedItem(rubric_id=rid, criterion=crit, score=None, status=Status.MISSING)
        for rid, crit in pairs
    ]


def _finish_for_review(db: Session, turn: Turn, reason: str, attempt: int) -> Turn | None:
    """End the turn without an AI score, with the rubric rows a person needs to score it."""
    try:
        items = _review_items(turn)
    except Exception as exc:  # An unavailable or changed bank must not strand the answer.
        log.warning("cannot restore rubric for turn %s: %s", turn.id, type(exc).__name__)
        return _finish(db, turn, "[]", None, "scoring failed; matching rubric unavailable", attempt)
    items_json = json.dumps([i.model_dump(mode="json") for i in items])
    return _finish(db, turn, items_json, None, reason, attempt)


def mark_for_human(db: Session, turn_id: int, reason: str, attempt: int = 0) -> None:
    """Flag a failed attempt for manual scoring if the database accepts the write."""
    turn = db.get(Turn, turn_id)
    if (
        turn is not None
        and turn.status == TurnStatus.SCORING.value
        and turn.scoring_attempt == attempt
    ):
        _finish_for_review(db, turn, reason, attempt)


def pending_attempts(db: Session) -> list[tuple[int, int]]:
    """Turns whose answer is stored but not yet scored, oldest first (to queue at startup)."""
    rows = db.exec(
        select(Turn.id, Turn.scoring_attempt)
        .where(col(Turn.status) == TurnStatus.SCORING.value)
        .order_by(col(Turn.answered_at), col(Turn.id))
    )
    return [(i, attempt) for i, attempt in rows if i is not None]


def unscored_turn_ids(db: Session) -> list[int]:
    return [turn_id for turn_id, _ in pending_attempts(db)]


class ScoringWorker:
    """One background thread that scores queued turns, each in its own database session.

    Every job carries the database engine, store and LLM client of the request that queued it,
    so a job always scores against the same database and model as that request (in tests:
    the in-memory database and the fake LLM, never the real ones).
    """

    def __init__(self, executor: Executor | None = None) -> None:
        self._executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="score")

    def enqueue_warm_up(self, load: Callable[[], None]) -> None:
        """Run model loading ahead of recovered and newly submitted jobs."""
        self._executor.submit(load)

    def enqueue(
        self,
        engine: Engine,
        get_store: Callable[[], VectorStore],
        get_llm: Callable[[], LLMClient],
        turn_id: int,
        attempt: int = 0,
    ) -> None:
        self._executor.submit(self._run, engine, get_store, get_llm, turn_id, attempt)

    def _run(
        self,
        engine: Engine,
        get_store: Callable[[], VectorStore],
        get_llm: Callable[[], LLMClient],
        turn_id: int,
        attempt: int = 0,
    ) -> None:
        try:
            with Session(engine) as db:
                turn = db.get(Turn, turn_id)
                if turn is None or turn.scoring_attempt != attempt:
                    return
                try:
                    llm = get_llm()
                except Exception as exc:  # e.g. bad model configuration
                    log.warning("cannot score turn %s: %s", turn_id, type(exc).__name__)
                    mark_for_human(db, turn_id, "scoring unavailable; score by hand", attempt)
                    return
                # The store is opened only for older turns without a rubric snapshot.
                score_turn(db, get_store, llm, turn_id)
        except Exception as exc:  # e.g. the database was locked while storing the result
            log.error("scoring worker error on turn %s: %s", turn_id, type(exc).__name__)
            self._give_up(engine, turn_id, attempt)

    @staticmethod
    def _give_up(engine: Engine, turn_id: int, attempt: int) -> None:
        """Try a fresh session. A second write failure can leave the turn pending."""
        try:
            with Session(engine) as db:
                mark_for_human(db, turn_id, "scoring error; score by hand", attempt)
        except Exception as exc:  # still SCORING: queued again at the next startup
            log.error("could not flag turn %s: %s", turn_id, type(exc).__name__)

    def shutdown(self) -> None:
        """Drop queued jobs (they are queued again at the next startup). Returns at once; a
        job already running carries on, and Python waits for it when the process exits. If
        it finishes after a newer attempt started, the compare-and-set in _finish drops it."""
        self._executor.shutdown(wait=False, cancel_futures=True)
