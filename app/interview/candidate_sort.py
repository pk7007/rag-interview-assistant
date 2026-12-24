"""The panel's candidate list for one position, sortable by performance on the job description.

JD performance (decided 2026-12-23/24, replacing the relevance-only answer search):
- Each JD bullet is a requirement; app/interview/jd_match.py lists the bank questions that test
  it. For each requirement, the candidate's asked question that matches it best supplies its
  accepted AI question score (0-5).
- A requirement is "scored", "pending" (still scoring), "flagged" (needs human review, never
  counted) or "not_tested" (no matching question was asked).
- JD performance is the mean over scored requirements, always shown with its coverage.

Guards: only candidates whose interview is finished, with no pending or flagged requirement and
at least one scored, are sorted by JD performance. Everyone else is listed after, newest first,
with the reason. The same holds for the panel-score sort (no panel scores yet -> listed after).
Nobody is hidden and nothing is selected: the panel decides.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, col, select

from app.interview.jd_match import RequirementMatch
from app.interview.models import (
    CandidateProfile,
    HumanScore,
    InterviewSession,
    SessionStatus,
    ShortlistEntry,
    Turn,
    TurnStatus,
)
from app.jobs import Job

SortKey = Literal["jd_performance", "panel_score", "applied", "name", "needs_review"]
Direction = Literal["asc", "desc"]
RequirementState = Literal["scored", "pending", "flagged", "not_tested"]
PAGE_SIZE = 25
DEFAULT_DIRECTION: dict[str, Direction] = {
    "jd_performance": "desc",
    "panel_score": "desc",
    "applied": "desc",
    "name": "asc",
    "needs_review": "desc",
}


class RequirementResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    requirement: str
    state: RequirementState
    question: str | None  # the asked question used for this requirement
    score: float | None  # its accepted AI question score, only when state == "scored"


class CandidateRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    session_id: str
    candidate_name: str
    experience: str
    status: str
    created_at: datetime
    num_questions: int
    questions_answered: int
    questions_scoring: int
    questions_needing_review: int
    shortlisted: bool  # the viewer's own mark
    jd_score: float | None
    jd_scored: int
    jd_total: int
    jd_complete: bool
    jd_note: str | None  # why JD performance is incomplete, in plain words
    requirements: list[RequirementResult]
    panel_score: float | None  # mean of every panelist's 0-5 rubric scores
    panel_items: int
    panelists: int
    listed_after: bool  # outside the sorted group for the chosen sort


class CandidatePage(BaseModel):
    req_id: str
    job_title: str
    requirements: list[str]
    sort: SortKey
    direction: Direction
    total: int
    page: int
    page_size: int
    sorted_count: int  # rows in the sorted group; the rest are listed after
    rows: list[CandidateRow]


def _requirement(match: RequirementMatch, turns: list[Turn]) -> RequirementResult:
    asked = [t for t in turns if t.qid in match.questions]
    if not asked:
        return RequirementResult(
            requirement=match.requirement, state="not_tested", question=None, score=None
        )
    best = max(asked, key=lambda t: (match.questions[t.qid], -t.position))
    if best.status == TurnStatus.SCORING.value:
        state: RequirementState = "pending"
    elif best.needs_human_review or best.question_score is None:
        state = "flagged"
    else:
        state = "scored"
    score = best.question_score if state == "scored" else None
    return RequirementResult(
        requirement=match.requirement, state=state, question=best.question, score=score
    )


def _note(session: InterviewSession, results: list[RequirementResult]) -> str | None:
    """Why JD performance cannot be sorted on yet; None when it can."""
    reasons = []
    if session.status != SessionStatus.COMPLETED.value:
        reasons.append("interview not finished")
    pending = sum(r.state == "pending" for r in results)
    flagged = sum(r.state == "flagged" for r in results)
    if pending:
        reasons.append(f"{pending} still scoring")
    if flagged:
        reasons.append(f"{flagged} need{'s' if flagged == 1 else ''} human review")
    if not any(r.state == "scored" for r in results) and not reasons:
        reasons.append("no requirement was tested")
    return "; ".join(reasons) or None


def _rows(
    db: Session, job: Job, matches: list[RequirementMatch], viewer_id: int
) -> list[CandidateRow]:
    pairs = list(
        db.exec(
            select(CandidateProfile, InterviewSession)
            .join(InterviewSession, col(InterviewSession.id) == col(CandidateProfile.session_id))
            .where(CandidateProfile.req_id == job.req_id)
        )
    )
    ids = [p.session_id for p, _ in pairs]
    turns: dict[str, list[Turn]] = defaultdict(list)
    for t in db.exec(select(Turn).where(col(Turn.session_id).in_(ids))):
        turns[t.session_id].append(t)
    human: dict[str, list[HumanScore]] = defaultdict(list)
    for h in db.exec(select(HumanScore).where(col(HumanScore.session_id).in_(ids))):
        human[h.session_id].append(h)
    marked = set(
        db.exec(
            select(ShortlistEntry.session_id).where(
                ShortlistEntry.panelist_id == viewer_id, col(ShortlistEntry.session_id).in_(ids)
            )
        )
    )
    rows = []
    for profile, session in pairs:
        answered = [
            t
            for t in turns[session.id]
            if t.status in (TurnStatus.ANSWERED.value, TurnStatus.SCORING.value)
        ]
        results = [_requirement(m, answered) for m in matches]
        scored = [r.score for r in results if r.state == "scored" and r.score is not None]
        note = _note(session, results)
        scores = human[session.id]
        rows.append(
            CandidateRow(
                session_id=session.id,
                candidate_name=f"{profile.first_name} {profile.last_name}",
                experience=profile.experience,
                status=session.status,
                created_at=session.created_at,
                num_questions=session.num_questions,
                questions_answered=len(answered),
                questions_scoring=sum(t.status == TurnStatus.SCORING.value for t in answered),
                questions_needing_review=sum(t.needs_human_review for t in answered),
                shortlisted=session.id in marked,
                jd_score=round(mean(scored), 2) if scored else None,
                jd_scored=len(scored),
                jd_total=len(matches),
                jd_complete=note is None,
                jd_note=note,
                requirements=results,
                panel_score=round(mean(h.score for h in scores), 2) if scores else None,
                panel_items=len({h.rubric_id for h in scores}),
                panelists=len({h.panelist_id for h in scores}),
                listed_after=False,
            )
        )
    return rows


def _newest_first(rows: list[CandidateRow]) -> list[CandidateRow]:
    return sorted(rows, key=lambda r: (-r.created_at.timestamp(), r.session_id))


def _ordered(rows: list[CandidateRow], sort: SortKey, direction: Direction) -> list[CandidateRow]:
    """Sort `rows`; for score sorts, rows without a usable score come after, newest first."""
    sign = -1 if direction == "desc" else 1
    if sort == "applied":
        return sorted(rows, key=lambda r: (sign * r.created_at.timestamp(), r.session_id))
    if sort == "name":
        return sorted(
            rows, key=lambda r: (r.candidate_name.casefold(), r.session_id), reverse=sign < 0
        )
    if sort == "needs_review":
        tie = _newest_first(rows)  # stable sort keeps newest-first inside equal counts
        return sorted(tie, key=lambda r: sign * r.questions_needing_review)
    if sort == "jd_performance":
        usable = [r for r in rows if r.jd_complete and r.jd_score is not None]
        value = {r.session_id: r.jd_score for r in usable}
    else:  # panel_score
        usable = [r for r in rows if r.panel_score is not None]
        value = {r.session_id: r.panel_score for r in usable}
    # Stable sort over newest-first: equal scores stay newest first, then by session id.
    ranked = sorted(_newest_first(usable), key=lambda r: sign * (value[r.session_id] or 0.0))
    rest = [r.model_copy(update={"listed_after": True}) for r in rows if r.session_id not in value]
    return ranked + _newest_first(rest)


def candidate_page(
    db: Session,
    job: Job,
    matches: list[RequirementMatch],
    viewer_id: int,
    sort: SortKey = "jd_performance",
    direction: Direction | None = None,
    page: int = 1,
    needs_review_only: bool = False,
) -> CandidatePage:
    """One page of the position's candidates, in the chosen order."""
    chosen = direction or DEFAULT_DIRECTION[sort]
    rows = _rows(db, job, matches, viewer_id)
    if needs_review_only:
        rows = [r for r in rows if r.questions_needing_review]
    ordered = _ordered(rows, sort, chosen)
    start = (page - 1) * PAGE_SIZE
    return CandidatePage(
        req_id=job.req_id,
        job_title=job.title,
        requirements=[m.requirement for m in matches],
        sort=sort,
        direction=chosen,
        total=len(ordered),
        page=page,
        page_size=PAGE_SIZE,
        sorted_count=sum(not r.listed_after for r in ordered),
        rows=ordered[start : start + PAGE_SIZE],
    )
