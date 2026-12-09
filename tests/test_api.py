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


@pytest.fixture
def client(db: Session, fake_store: VectorStore, masker: Masker) -> Iterator[TestClient]:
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
    report = client.get(f"/sessions/{sid}/report").json()
    assert report["summary"]["questions_answered"] == 2
    assert "human panel" in report["notice"]
    assert all(q["human_score"] is None for q in report["questions"])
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
    for r in (client.get("/sessions/nope/next"), client.get("/sessions/nope/report")):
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
    r = client.get(f"/sessions/{sid}/report")
    assert r.status_code == 200
    assert r.json()["summary"]["questions_answered"] == 0
