"""Candidate list sorted by performance on the job description (JD), with its guards.

Unit tests build rows directly; route tests use the shared test app. FakeEmbedder and
FakeLLMClient only, dummy names only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api import app
from app.auth import create_panelist
from app.deps import get_store
from app.errors import IndexNotBuiltError
from app.interview.candidate_sort import PAGE_SIZE, CandidatePage, _ts, candidate_page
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
from tests.test_api import (  # noqa: F401  (client, cv_dir and panel are fixtures)
    PASSWORD,
    TEST_JOBS,
    _answer_one,
    _sign_in,
    _start,
    client,
    cv_dir,
    panel,
)

JOB = TEST_JOBS.jobs[1]  # REQ-0002
MATCHES = [
    RequirementMatch(requirement="Write SQL", questions={"q-a": 0.6, "q-b": 0.4}),
    RequirementMatch(requirement="Build pipelines", questions={"q-c": 0.5}),
    RequirementMatch(requirement="Mentor juniors", questions={}),  # no question tests it
]
T0 = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
DONE = TurnStatus.ANSWERED.value
SCORING = TurnStatus.SCORING.value
COMPLETED = SessionStatus.COMPLETED.value

# (qid, turn status, question_score, needs_human_review)
TurnSpec = tuple[str, str, float | None, bool]


@pytest.fixture
def viewers(db: Session) -> tuple[int, int]:
    """Two dummy panelists: the viewer and a colleague."""
    a = create_panelist(db, "panel.viewer", "Viewer (dummy)", PASSWORD)
    b = create_panelist(db, "panel.other", "Other (dummy)", PASSWORD)
    assert a.id is not None and b.id is not None
    return a.id, b.id


def _candidate(
    db: Session, name: str, minutes: int, turns: list[TurnSpec], status: str = COMPLETED
) -> str:
    session = InterviewSession(
        role="data",
        num_questions=len(turns),
        current_difficulty=2,
        seed=1,
        status=status,
        created_at=T0 + timedelta(minutes=minutes),
    )
    db.add(session)
    db.flush()
    first, last = name.split()
    db.add(
        CandidateProfile(
            session_id=session.id,
            req_id=JOB.req_id,
            job_title=JOB.title,
            first_name=first,
            last_name=last,
            email=f"{first.lower()}@example.com",
            phone="+91 90000 00000",
            experience="1-3 years",
            message="dummy",
        )
    )
    for position, (qid, turn_status, score, flagged) in enumerate(turns, start=1):
        db.add(
            Turn(
                session_id=session.id,
                position=position,
                qid=qid,
                question=f"Question {qid}",
                topic="sql",
                difficulty=2,
                status=turn_status,
                masked_answer="a masked answer",
                question_score=score,
                needs_human_review=flagged,
            )
        )
    db.commit()
    return session.id


def _page(db: Session, viewer: int = 0, **kwargs: object) -> CandidatePage:
    return candidate_page(db, JOB, MATCHES, viewer, **kwargs)  # type: ignore[arg-type]


def _names(page: CandidatePage) -> list[str]:
    return [r.candidate_name for r in page.rows]


def test_jd_performance_is_the_mean_of_scored_requirements_with_coverage(db: Session) -> None:
    _candidate(db, "Asha Dummy", 0, [("q-a", DONE, 4.0, False), ("q-c", DONE, 2.0, False)])
    row = _page(db).rows[0]
    assert (row.jd_score, row.jd_scored, row.jd_total) == (3.0, 2, 3)
    assert row.jd_complete and row.jd_note is None
    states = [(r.requirement, r.state, r.score) for r in row.requirements]
    assert states == [
        ("Write SQL", "scored", 4.0),
        ("Build pipelines", "scored", 2.0),
        ("Mentor juniors", "not_tested", None),
    ]
    assert row.requirements[0].question == "Question q-a"


def test_the_best_matching_question_answers_a_requirement(db: Session) -> None:
    # q-a (0.6) matches "Write SQL" better than q-b (0.4): its score counts, not q-b's.
    _candidate(db, "Ben Dummy", 0, [("q-b", DONE, 1.0, False), ("q-a", DONE, 5.0, False)])
    assert _page(db).rows[0].requirements[0].score == 5.0


@pytest.mark.parametrize(
    ("turns", "status", "note"),
    [
        ([("q-a", DONE, None, True)], COMPLETED, "1 needs human review"),
        ([("q-a", SCORING, None, False)], COMPLETED, "1 still scoring"),
        ([("q-a", DONE, 4.0, False)], SessionStatus.ACTIVE.value, "interview not finished"),
        ([("q-x", DONE, 4.0, False)], COMPLETED, "no requirement was tested"),
    ],
)
def test_incomplete_candidates_say_why(
    db: Session, turns: list[TurnSpec], status: str, note: str
) -> None:
    _candidate(db, "Cara Dummy", 0, turns, status=status)
    row = _page(db).rows[0]
    assert not row.jd_complete and row.jd_note == note
    assert row.listed_after  # outside the sorted group for the JD sort


def test_a_flagged_answer_with_a_score_is_never_counted(db: Session) -> None:
    _candidate(db, "Dev Dummy", 0, [("q-a", DONE, 5.0, True), ("q-c", DONE, 2.0, False)])
    row = _page(db).rows[0]
    assert row.requirements[0].state == "flagged" and row.requirements[0].score is None
    assert row.jd_score == 2.0 and not row.jd_complete


def test_a_flagged_best_match_decides_even_when_a_weaker_match_has_a_score(
    db: Session,
) -> None:
    # q-a (0.6) is flagged; q-b (0.4) has a score. The best match decides: the requirement waits
    # for a person instead of quietly using the weaker answer.
    _candidate(db, "Gita Dummy", 0, [("q-a", DONE, None, True), ("q-b", DONE, 4.0, False)])
    row = _page(db).rows[0]
    assert row.requirements[0].state == "flagged" and row.requirements[0].question == "Question q-a"
    assert row.jd_score is None and row.listed_after


def test_one_question_counts_for_one_requirement_only(db: Session) -> None:
    shared = [
        RequirementMatch(requirement="Write SQL", questions={"q-a": 0.6}),
        RequirementMatch(requirement="Tune queries", questions={"q-a": 0.5, "q-c": 0.4}),
    ]
    _candidate(db, "Hari Dummy", 0, [("q-a", DONE, 5.0, False)])
    _candidate(db, "Isha Dummy", 1, [("q-a", DONE, 5.0, False), ("q-c", DONE, 2.0, False)])
    rows = {r.candidate_name: r for r in candidate_page(db, JOB, shared, 0).rows}
    # Hari's one answer fills "Write SQL" (its best match), not both requirements.
    hari = rows["Hari Dummy"]
    assert [r.state for r in hari.requirements] == ["scored", "not_tested"]
    assert (hari.jd_score, hari.jd_scored) == (5.0, 1)
    # Isha's q-c answers the second requirement.
    isha = rows["Isha Dummy"]
    assert [r.score for r in isha.requirements] == [5.0, 2.0] and isha.jd_scored == 2


def test_more_requirements_scored_comes_first_in_either_direction(db: Session) -> None:
    _candidate(db, "Narrow Dummy", 0, [("q-a", DONE, 5.0, False)])  # 1 of 3 scored, 5.0
    _candidate(db, "Broad Dummy", 1, [("q-a", DONE, 4.0, False), ("q-c", DONE, 3.0, False)])
    assert _names(_page(db)) == ["Broad Dummy", "Narrow Dummy"]  # 2 of 3 at 3.5 first
    assert _names(_page(db, direction="asc")) == ["Broad Dummy", "Narrow Dummy"]


def test_a_position_with_no_requirements_lists_everyone_after(db: Session) -> None:
    _candidate(db, "Jaya Dummy", 0, [("q-a", DONE, 4.0, False)])
    page = candidate_page(db, JOB, [], 0)
    row = page.rows[0]
    assert (row.jd_total, row.jd_scored, row.jd_score) == (0, 0, None)
    assert row.listed_after and page.sorted_count == 0 and page.requirements == []


def test_naive_and_aware_times_compare_as_utc() -> None:
    assert _ts(datetime(2026, 12, 20, 9, 0)) == _ts(T0)


def test_jd_sort_orders_complete_candidates_and_lists_the_rest_after(db: Session) -> None:
    _candidate(db, "Low Dummy", 0, [("q-a", DONE, 1.0, False)])
    _candidate(db, "High Dummy", 1, [("q-a", DONE, 5.0, False)])
    _candidate(db, "Pending Dummy", 2, [("q-a", SCORING, None, False)])
    _candidate(db, "Mid Dummy", 3, [("q-a", DONE, 3.0, False)])
    _candidate(db, "Flagged Dummy", 4, [("q-a", DONE, None, True)])

    best_first = _page(db)
    assert best_first.direction == "desc" and best_first.sorted_count == 3
    assert _names(best_first) == [
        "High Dummy",
        "Mid Dummy",
        "Low Dummy",
        "Flagged Dummy",  # listed after, newest first
        "Pending Dummy",
    ]
    lowest_first = _page(db, direction="asc")
    assert _names(lowest_first)[:3] == ["Low Dummy", "Mid Dummy", "High Dummy"]
    assert _names(lowest_first)[3:] == ["Flagged Dummy", "Pending Dummy"]  # still after


def test_equal_scores_keep_the_newest_application_first(db: Session) -> None:
    _candidate(db, "Older Dummy", 0, [("q-a", DONE, 4.0, False)])
    _candidate(db, "Newer Dummy", 5, [("q-a", DONE, 4.0, False)])
    assert _names(_page(db)) == ["Newer Dummy", "Older Dummy"]
    assert _names(_page(db, direction="asc")) == ["Newer Dummy", "Older Dummy"]


def test_panel_score_sort_uses_peoples_marks_and_lists_unscored_after(
    db: Session, viewers: tuple[int, int]
) -> None:
    low = _candidate(db, "Low Dummy", 0, [("q-a", DONE, 5.0, False)])
    high = _candidate(db, "High Dummy", 1, [("q-a", DONE, 1.0, False)])
    _candidate(db, "None Dummy", 2, [("q-a", DONE, 3.0, False)])
    me, other = viewers
    for sid, panelist, score in ((low, me, 1), (low, other, 2), (high, me, 5)):
        db.add(HumanScore(session_id=sid, rubric_id="q-a-r1", panelist_id=panelist, score=score))
    db.commit()
    page = _page(db, me, sort="panel_score")
    assert _names(page) == ["High Dummy", "Low Dummy", "None Dummy"]
    low_row = page.rows[1]
    assert (low_row.panel_score, low_row.panel_items, low_row.panelists) == (1.5, 1, 2)
    assert page.rows[2].listed_after and page.sorted_count == 2


def test_name_applied_and_review_sorts_and_the_review_filter(db: Session) -> None:
    _candidate(db, "Bea Dummy", 0, [("q-a", DONE, None, True), ("q-c", DONE, None, True)])
    _candidate(db, "aron Dummy", 1, [("q-a", DONE, 4.0, False)])
    _candidate(db, "Chen Dummy", 2, [("q-a", DONE, None, True)])
    assert _names(_page(db, sort="name")) == ["aron Dummy", "Bea Dummy", "Chen Dummy"]
    assert _names(_page(db, sort="applied")) == ["Chen Dummy", "aron Dummy", "Bea Dummy"]
    assert _names(_page(db, sort="applied", direction="asc"))[0] == "Bea Dummy"
    assert _names(_page(db, sort="needs_review")) == ["Bea Dummy", "Chen Dummy", "aron Dummy"]
    only_review = _page(db, sort="name", needs_review_only=True)
    assert _names(only_review) == ["Bea Dummy", "Chen Dummy"] and only_review.total == 2
    assert all(not r.listed_after for r in _page(db, sort="name").rows)


def test_pages_hold_25_rows_and_the_shortlist_mark_is_the_viewers_own(
    db: Session, viewers: tuple[int, int]
) -> None:
    ids = [
        _candidate(db, f"Person{n:02d} Dummy", n, [("q-a", DONE, 3.0, False)]) for n in range(27)
    ]
    me, other = viewers
    db.add(ShortlistEntry(panelist_id=me, session_id=ids[0]))
    db.add(ShortlistEntry(panelist_id=other, session_id=ids[1]))
    db.commit()
    first = _page(db, me, sort="applied")
    second = _page(db, me, sort="applied", page=2)
    assert len(first.rows) == PAGE_SIZE and len(second.rows) == 2 and first.total == 27
    marked = {r.session_id for r in first.rows + second.rows if r.shortlisted}
    assert marked == {ids[0]}


# ---- the route -------------------------------------------------------------------------------


def test_route_needs_sign_in_and_an_assigned_position(
    client: TestClient,  # noqa: F811
    db: Session,
    panel: dict[str, str],  # noqa: F811
) -> None:
    params = {"req_id": "REQ-0002"}
    assert client.get("/candidates", params=params).status_code == 401
    create_panelist(db, "panel.cara", "Cara (dummy)", PASSWORD)
    cara = _sign_in(client, "panel.cara")  # no positions assigned to her
    assert client.get("/candidates", params=params, headers=cara).status_code == 404
    unknown = client.get("/candidates", params={"req_id": "REQ-0007"}, headers=panel)
    assert unknown.status_code == 404


def test_an_unassigned_position_is_404_even_when_the_index_is_missing(
    client: TestClient,  # noqa: F811
    db: Session,
    panel: dict[str, str],  # noqa: F811
) -> None:
    def no_index() -> None:
        raise IndexNotBuiltError("run make ingest")

    app.dependency_overrides[get_store] = no_index  # the client fixture clears overrides
    create_panelist(db, "panel.dina", "Dina (dummy)", PASSWORD)
    dina = _sign_in(client, "panel.dina")  # nothing assigned
    params = {"req_id": "REQ-0002"}
    assert client.get("/candidates", params=params, headers=dina).status_code == 404
    assert client.get("/candidates", params=params, headers=panel).status_code == 503


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"req_id": "REQ-0002", "page": 1001},
        {"req_id": "nope"},
        {"req_id": "REQ-0002", "sort": "ai_rank"},
        {"req_id": "REQ-0002", "direction": "up"},
        {"req_id": "REQ-0002", "page": 0},
    ],
)
def test_route_rejects_bad_input(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    params: dict[str, object],
) -> None:
    assert client.get("/candidates", params=params, headers=panel).status_code == 422


def test_route_lists_the_positions_candidates_with_the_jd(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
) -> None:
    sid = _start(client, n=2)
    _answer_one(client, sid)
    _start(client, n=1)  # another position: not listed
    r = client.get("/candidates", params={"req_id": "REQ-0002"}, headers=panel)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["requirements"] == ["Write SQL"] and body["sort"] == "jd_performance"
    assert [row["session_id"] for row in body["rows"]] == [sid]
    row = body["rows"][0]
    assert row["jd_total"] == 1 and row["questions_answered"] == 1
    assert row["jd_complete"] is False  # one of two questions answered: interview not finished
    assert row["jd_note"].startswith("interview not finished")
