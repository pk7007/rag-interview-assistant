"""HTTP API end to end with TestClient. FakeLLMClient, FakeEmbedder store, in-memory DB."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api import app, get_db, get_llm, get_masker_dep, get_store
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore
from tests.conftest import grounded_reply

PANEL = {"X-Panel-Token": "test-panel-token"}


@pytest.fixture
def client(
    db: Session, fake_store: VectorStore, masker: Masker, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("BEACON_PANEL_TOKEN", PANEL["X-Panel-Token"])
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_store] = lambda: fake_store
    app.dependency_overrides[get_masker_dep] = lambda: masker
    app.dependency_overrides[get_llm] = lambda: FakeLLMClient([grounded_reply(4)] * 10)
    yield TestClient(app)
    app.dependency_overrides.clear()


def _start(client: TestClient, n: int = 2, role: str = "data") -> str:
    r = client.post("/sessions", json={"role": role, "num_questions": n})
    assert r.status_code == 201, r.text
    return str(r.json()["session_id"])


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_full_flow_over_http(client: TestClient) -> None:
    sid = _start(client, n=2)
    for position in (1, 2):
        nxt = client.get(f"/sessions/{sid}/next").json()
        assert nxt["done"] is False
        q = nxt["question"]
        assert q["position"] == position and q["total"] == 2
        r = client.post(
            f"/sessions/{sid}/answers",
            json={"qid": q["qid"], "answer": "LEFT JOIN keeps all rows from the left table."},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"received", "position", "session_complete"}  # no scores leak
        assert body["session_complete"] is (position == 2)

    assert client.get(f"/sessions/{sid}/next").json() == {"done": True, "question": None}
    report = client.get(f"/sessions/{sid}/report", headers=PANEL).json()
    assert report["summary"]["questions_answered"] == 2
    assert "human panel" in report["notice"]
    assert all(q["human_scores"] == {} for q in report["questions"])  # only people fill these
    assert report["summary"]["human_scored_items"] == 0
    assert all(i["accepted"] for q in report["questions"] for i in q["items"])


@pytest.mark.parametrize(
    "body",
    [
        {"role": "frontend"},
        {"role": "data", "num_questions": 0},
        {"role": "data", "num_questions": 11},
        {"role": "data", "start_difficulty": 4},
        {"role": "data", "extra": True},
    ],
)
def test_bad_session_request_422(client: TestClient, body: dict) -> None:  # type: ignore[type-arg]
    assert client.post("/sessions", json=body).status_code == 422


def test_answer_validation(client: TestClient) -> None:
    sid = _start(client)
    qid = client.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    too_long = client.post(f"/sessions/{sid}/answers", json={"qid": qid, "answer": "x" * 5001})
    assert too_long.status_code == 422
    empty = client.post(f"/sessions/{sid}/answers", json={"qid": qid, "answer": ""})
    assert empty.status_code == 422


def test_wrong_qid_409(client: TestClient) -> None:
    sid = _start(client)
    client.get(f"/sessions/{sid}/next")
    r = client.post(f"/sessions/{sid}/answers", json={"qid": "data-sql-999", "answer": "hi"})
    assert r.status_code == 409
    assert r.json()["error"] == "answer_mismatch"


def test_unknown_session_404(client: TestClient) -> None:
    for r in (
        client.get("/sessions/nope/next"),
        client.get("/sessions/nope"),
        client.get("/sessions/nope/report", headers=PANEL),
    ):
        assert r.status_code == 404
        assert r.json()["error"] == "session_not_found"


def test_cors_allows_only_local_frontend(client: TestClient) -> None:
    ok = client.options(
        "/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers


# ---- review fixes ------------------------------------------------------------------------------


def test_whitespace_only_answer_is_rejected(client: TestClient) -> None:
    sid = _start(client)
    qid = client.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    r = client.post(f"/sessions/{sid}/answers", json={"qid": qid, "answer": "   \n\t "})
    assert r.status_code == 422


def test_422_body_does_not_echo_the_answer(client: TestClient) -> None:
    sid = _start(client)
    secret = "priya@example.com " * 400  # too long, so it fails validation
    r = client.post(f"/sessions/{sid}/answers", json={"qid": "q", "answer": secret})
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_request"
    assert "priya@example.com" not in r.text
    assert "answer" in r.json()["message"]


def test_unexpected_error_is_500_with_cors_headers(client: TestClient) -> None:
    app.dependency_overrides[get_store] = lambda: object()  # breaks question selection
    sid = _start(client)
    r = client.get(f"/sessions/{sid}/next", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 500
    assert r.json() == {"error": "internal_error", "message": "Something went wrong."}
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_report_needs_only_the_database(client: TestClient) -> None:
    sid = _start(client)

    def no_index() -> None:
        raise AssertionError("the report must not load the vector store")

    app.dependency_overrides[get_store] = no_index
    r = client.get(f"/sessions/{sid}/report", headers=PANEL)
    assert r.status_code == 200
    assert r.json()["summary"]["questions_answered"] == 0


# ---- panel token and human scores ------------------------------------------------------------


def _answer_one(client: TestClient, sid: str) -> str:
    qid = client.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    r = client.post(
        f"/sessions/{sid}/answers", json={"qid": qid, "answer": "Window functions keep all rows."}
    )
    assert r.status_code == 200, r.text
    return str(qid)


@pytest.mark.parametrize("headers", [{}, {"X-Panel-Token": "wrong"}])
def test_panel_routes_need_the_token(client: TestClient, headers: dict[str, str]) -> None:
    sid = _start(client)
    for r in (
        client.get(f"/sessions/{sid}/report", headers=headers),
        client.get("/sessions", headers=headers),
        client.put(
            f"/sessions/{sid}/human-scores",
            json={"scores": [{"rubric_id": "x", "score": 1}]},
            headers=headers,
        ),
    ):
        assert r.status_code == 401
        assert r.json()["error"] == "panel_auth_required"


def test_panel_routes_fail_closed_without_configured_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _start(client)
    monkeypatch.delenv("BEACON_PANEL_TOKEN")
    r = client.get(f"/sessions/{sid}/report", headers=PANEL)
    assert r.status_code == 503
    assert r.json()["error"] == "config_error"


def test_candidate_session_info_has_no_scores(client: TestClient) -> None:
    sid = _start(client, n=3)
    body = client.get(f"/sessions/{sid}").json()
    assert body == {"session_id": sid, "role": "data", "num_questions": 3, "status": "active"}


def test_session_list_for_panel(client: TestClient) -> None:
    sid = _start(client)
    _answer_one(client, sid)
    rows = client.get("/sessions", headers=PANEL).json()
    row = next(r for r in rows if r["session_id"] == sid)
    assert row["questions_answered"] == 1 and row["num_questions"] == 2


def test_human_scores_round_trip(client: TestClient) -> None:
    sid = _start(client)
    qid = _answer_one(client, sid)
    rid = f"{qid}-r1"
    r = client.put(
        f"/sessions/{sid}/human-scores",
        json={"scores": [{"rubric_id": rid, "score": 3}]},
        headers=PANEL,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"human_scores": {rid: 3}}
    report = client.get(f"/sessions/{sid}/report", headers=PANEL).json()
    assert report["questions"][0]["human_scores"] == {rid: 3}
    assert report["summary"]["human_scored_items"] == 1

    cleared = client.put(
        f"/sessions/{sid}/human-scores",
        json={"scores": [{"rubric_id": rid, "score": None}]},
        headers=PANEL,
    )
    assert cleared.json() == {"human_scores": {}}


@pytest.mark.parametrize(
    "score_item",
    [
        {"rubric_id": "data-sql-999-r1", "score": 3},  # not a rubric item of this session
        {"rubric_id": "QID-r1", "score": 6},  # out of range
    ],
)
def test_bad_human_scores_rejected(client: TestClient, score_item: dict[str, object]) -> None:
    sid = _start(client)
    qid = _answer_one(client, sid)
    item = {**score_item, "rubric_id": str(score_item["rubric_id"]).replace("QID", qid)}
    r = client.put(f"/sessions/{sid}/human-scores", json={"scores": [item]}, headers=PANEL)
    assert r.status_code == 422


def test_cors_allows_panel_header(client: TestClient) -> None:
    r = client.options(
        "/sessions",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "X-Panel-Token, Content-Type",
        },
    )
    assert r.status_code == 200
    assert "x-panel-token" in r.headers.get("access-control-allow-headers", "").lower()
