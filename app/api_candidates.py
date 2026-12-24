"""Panel route: one position's candidates, sortable by performance on the job description.

Sign-in required; only positions assigned to the panelist (others answer 404, like an unknown
position). There is no free text, so nothing typed by a person reaches retrieval or the logs.
Errors are raised as module exceptions; app/api.py turns them into HTTP responses.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api_jobs import JobsDep
from app.api_panel import DbDep, PanelistDep, _id, _no_store
from app.assignments import allowed_req_ids
from app.deps import get_store
from app.errors import JobNotFoundError
from app.interview.candidate_sort import CandidatePage, Direction, SortKey, candidate_page
from app.interview.jd_match import requirement_matches
from app.jobs import REQ_ID_PATTERN
from app.retrieval.store import VectorStore

router = APIRouter(tags=["panel"], dependencies=[Depends(_no_store)])


@router.get("/candidates")
def candidates(
    db: DbDep,
    panelist: PanelistDep,
    jobs: JobsDep,
    store: Annotated[VectorStore, Depends(get_store)],
    req_id: Annotated[str, Query(pattern=REQ_ID_PATTERN)],
    sort: SortKey = "jd_performance",
    direction: Direction | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    needs_review: bool = False,
) -> CandidatePage:
    """The position's candidates. Sorting by JD performance or panel score lists candidates
    without a usable score after the others, with the reason; the panel decides."""
    viewer = _id(panelist)
    if req_id not in allowed_req_ids(db, viewer):  # the same 404 as an unknown position
        raise JobNotFoundError(f"no position {req_id!r}")
    job = jobs.get(req_id)
    return candidate_page(
        db,
        job,
        requirement_matches(store, job),
        viewer,
        sort=sort,
        direction=direction,
        page=page,
        needs_review_only=needs_review,
    )
