"""P04: a panelist sees only applications for the positions assigned to them."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.assignments import assign, list_assignments, unassign
from app.auth import create_panelist
from app.errors import PanelistError
from scripts.panelist import main as panelist_cli
from tests.test_api import (  # noqa: F401  (fixtures)
    PASSWORD,
    _answer_one,
    _sign_in,
    _start,
    client,
    cv_dir,
)


@pytest.fixture
def cara(client: TestClient, db: Session) -> dict[str, str]:  # noqa: F811
    """A signed-in panelist with no positions yet."""
    create_panelist(db, "panel.cara", "Cara (dummy)", PASSWORD)
    return _sign_in(client, "panel.cara")


def _session_routes(client: TestClient, sid: str, headers: dict[str, str]) -> list[int]:  # noqa: F811
    return [
        client.get(f"/sessions/{sid}/report", headers=headers).status_code,
        client.get(f"/sessions/{sid}/cv", headers=headers).status_code,
        client.put(
            f"/sessions/{sid}/human-scores",
            json={"scores": [{"rubric_id": "x", "score": 1}]},
            headers=headers,
        ).status_code,
        client.get(f"/sessions/{sid}/review-history", headers=headers).status_code,
        client.post(
            f"/sessions/{sid}/turns/1/retry", json={"version": 0}, headers=headers
        ).status_code,
        client.put(f"/shortlist/{sid}", json={"selected": True}, headers=headers).status_code,
    ]


def test_no_assignments_means_nothing_is_visible(
    client: TestClient,  # noqa: F811
    cara: dict[str, str],
) -> None:
    sid = _start(client, n=1)
    _answer_one(client, sid)
    assert client.get("/sessions", headers=cara).json() == []
    assert _session_routes(client, sid, cara) == [404] * 6
    assert client.get("/discovery/jobs", headers=cara).json() == []
    search = client.post("/search/candidates", json={"req_id": "REQ-0001"}, headers=cara)
    assert search.status_code == 404
    assert client.get("/shortlist", headers=cara).json() == []


def test_assignment_opens_only_that_position(
    client: TestClient,  # noqa: F811
    db: Session,
    cara: dict[str, str],
) -> None:
    mine = _start(client, n=1)  # REQ-0001
    other = _start(client, n=2)  # REQ-0002
    assert assign(db, "panel.cara", "REQ-0001") is True
    assert [r["session_id"] for r in client.get("/sessions", headers=cara).json()] == [mine]
    assert client.get(f"/sessions/{mine}/report", headers=cara).status_code == 200
    assert client.get(f"/sessions/{other}/report", headers=cara).status_code == 404
    jobs = client.get("/discovery/jobs", headers=cara).json()
    assert [j["req_id"] for j in jobs] == ["REQ-0001"]

    # A shortlist mark stays stored but is hidden once the position is unassigned.
    assert client.put(f"/shortlist/{mine}", json={"selected": True}, headers=cara).is_success
    assert client.get("/shortlist", headers=cara).json() == [mine]
    assert unassign(db, "panel.cara", "REQ-0001") is True
    assert client.get("/shortlist", headers=cara).json() == []
    assert client.get(f"/sessions/{mine}/report", headers=cara).status_code == 404


def test_candidate_list_is_limited_to_assigned_positions(
    client: TestClient,  # noqa: F811
    db: Session,
    cara: dict[str, str],
) -> None:
    sid = _start(client, n=1)
    _answer_one(client, sid)
    params = {"req_id": "REQ-0001"}
    assert client.get("/candidates", params=params, headers=cara).status_code == 404
    assign(db, "panel.cara", "REQ-0001")
    r = client.get("/candidates", params=params, headers=cara)
    assert [row["session_id"] for row in r.json()["rows"]] == [sid]


def test_assign_helpers_and_cli(
    db: Session,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_panelist(db, "panel.dev", "Dev (dummy)", PASSWORD)
    assert assign(db, " Panel.Dev ", "REQ-0001") is True
    assert assign(db, "panel.dev", "REQ-0001") is False  # already assigned
    assert list_assignments(db) == [("panel.dev", "REQ-0001")]
    assert unassign(db, "panel.dev", "REQ-0002") is False
    with pytest.raises(PanelistError):
        assign(db, "panel.nobody", "REQ-0001")

    # The CLI refuses a malformed position id before touching the database.
    with pytest.raises(SystemExit):
        panelist_cli(["assign", "panel.dev", "not-a-req"])
    assert "REQ-0001" in capsys.readouterr().err
