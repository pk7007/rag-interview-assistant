"""Panel-only evidence discovery. Read a bounded page before extracting or embedding."""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func
from sqlmodel import col, select

from app.api_jobs import JobsDep
from app.api_panel import CvDirDep, DbDep, PanelistDep, _id, _no_store
from app.assignments import allowed_req_ids
from app.cv_extract import MAX_CHARS, ExtractionTimeout, extract_cv
from app.deps import get_cv_parsing, get_masker_dep, get_reranker, get_store
from app.errors import CvIntegrityError, CvNotFoundError, JobNotFoundError
from app.interview.discovery import (
    Evidence,
    Passage,
    match_passages,
    passages,
    remove_placeholders,
    skills_in,
)
from app.interview.models import CandidateProfile, Turn
from app.interview.panel import stored_cv
from app.jobs import Job
from app.masking import Masker, fold_text
from app.retrieval.hybrid import Reranker
from app.retrieval.store import VectorStore
from app.shortlist import shortlisted

router = APIRouter(tags=["panel"], dependencies=[Depends(_no_store)])
PAGE_SIZE = 10


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    req_id: str = Field(pattern=r"^REQ-\d{4}$")
    q: str = Field(default="", max_length=200)
    shortlisted_only: StrictBool = False
    offset: int = Field(default=0, ge=0, le=2_147_483_647, strict=True)


class ApplicationEvidence(BaseModel):
    session_id: str
    candidate_name: str
    experience: str
    shortlisted: bool
    cv_status: Literal["ready", "unavailable", "unreadable", "timeout", "disabled"] = "unavailable"
    cv_limited: bool = False
    skills: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class DiscoveryPage(BaseModel):
    total: int
    requirements: list[str]
    results: list[ApplicationEvidence]


@router.get("/discovery/jobs")
def discovery_jobs(panelist: PanelistDep, db: DbDep, jobs: JobsDep) -> tuple[Job, ...]:
    """The positions assigned to this panelist. Closed ones remain available to reviewers."""
    allowed = allowed_req_ids(db, _id(panelist))
    return tuple(job for job in jobs.jobs if job.req_id in allowed)


def _cv_passages(
    db: DbDep,
    folder: CvDirDep,
    person: CandidateProfile,
    result: ApplicationEvidence,
    masker: Masker,
) -> list[Passage]:
    try:
        cv, data = stored_cv(db, folder, person.session_id)
    except (CvNotFoundError, CvIntegrityError, OSError):
        return []
    try:
        text = extract_cv(data, cv.kind, report_timeout=True)
    except ExtractionTimeout:
        result.cv_status = "timeout"
        return []
    at_limit = len(text) >= MAX_CHARS
    if not text.strip():
        result.cv_status = "unreadable"
        return []
    # Suppress exact applicant identifiers as an additional guard for uncommon names.
    text = fold_text(text)
    for field in (person.email, person.phone, person.first_name, person.last_name):
        value = fold_text(field or "").strip()
        if not value:  # an empty pattern would match at every word boundary and split words
            continue
        text = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", " ", text, flags=re.I)
    masked = masker.mask(text).text
    result.cv_status = "ready"
    result.skills = skills_in(masked)
    chunks = passages(person.session_id, "CV", masked)
    result.cv_limited = at_limit or len(chunks) > 100
    return chunks[:100]


@router.post("/search/candidates")
def discover(
    request: Request,
    body: DiscoveryRequest,
    db: DbDep,
    panelist: PanelistDep,
    folder: CvDirDep,
    jobs: JobsDep,
    masker: Annotated[Masker, Depends(get_masker_dep)],
    store: Annotated[VectorStore, Depends(get_store)],
    reranker: Annotated[Reranker, Depends(get_reranker)],
    cv_parsing: Annotated[bool, Depends(get_cv_parsing)],
) -> DiscoveryPage:
    viewer = _id(panelist)
    request.app.state.search_budget.consume(viewer)
    if body.req_id not in allowed_req_ids(db, viewer):  # the same 404 as an unknown position
        raise JobNotFoundError(f"no position {body.req_id!r}")
    job = jobs.get(body.req_id)
    inputs = [body.q] if body.q.strip() else list(job.description)
    queries = [remove_placeholders(masker.mask(q).text) for q in inputs]
    queries = [q for q in queries if any(c.isalnum() for c in q)]
    if not queries:
        return DiscoveryPage(total=0, requirements=[], results=[])
    selected = set(shortlisted(db, viewer))
    stmt = select(CandidateProfile).where(CandidateProfile.req_id == body.req_id)
    if body.shortlisted_only:
        stmt = stmt.where(col(CandidateProfile.session_id).in_(selected))
    total = db.exec(select(func.count()).select_from(stmt.subquery())).one()
    profiles = db.exec(
        stmt.order_by(col(CandidateProfile.created_at).desc(), CandidateProfile.session_id)
        .offset(body.offset)
        .limit(PAGE_SIZE)
    ).all()
    page = DiscoveryPage(total=total, requirements=queries, results=[])
    if not profiles:
        return page
    items: list[Passage] = []
    for profile in profiles:
        result = ApplicationEvidence(
            session_id=profile.session_id,
            candidate_name=f"{profile.first_name} {profile.last_name}",
            experience=profile.experience,
            shortlisted=profile.session_id in selected,
        )
        if cv_parsing:
            items.extend(_cv_passages(db, folder, profile, result, masker))
        else:
            result.cv_status = "disabled"
        page.results.append(result)
    turns = db.exec(
        select(Turn)
        .where(col(Turn.session_id).in_([p.session_id for p in profiles]))
        .order_by(col(Turn.position))
    )
    for turn in turns:
        if turn.masked_answer:
            items.extend(
                passages(turn.session_id, f"Answer {turn.position}", turn.masked_answer)[:40]
            )
    found = match_passages(queries, items, store.embedder, reranker)
    for result in page.results:
        result.evidence = found.get(result.session_id, [])
    return page
