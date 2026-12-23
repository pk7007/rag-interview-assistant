"""HTTP API end to end with TestClient. FakeLLMClient, FakeEmbedder store, in-memory DB."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Request, Response
from sqlmodel import Session

from app.api import app, get_db, get_llm, get_masker_dep, get_store
from app.api_candidate import get_schedule
from app.api_jobs import get_jobs, today
from app.assignments import assign
from app.auth import create_panelist, set_active
from app.deps import get_cv_dir
from app.jobs import Job, JobBoard
from app.kb.schema import Role
from app.llm.client import FakeLLMClient
from app.masking import Masker
from app.retrieval.store import VectorStore
from tests.conftest import grounded_reply

PASSWORD = "dummy-password-123"  # test-only, for dummy panelists

# Dummy application form details (made up; never real candidate data).
CANDIDATE = {
    "first_name": "Dummyfirst",
    "last_name": "Dummylast",
    "email": "test.candidate@example.com",
    "phone": "+91 90000 00000",
    "experience": "1-3 years",
    "message": "Applying for the dummy data role.",
}


# A tiny dummy "PDF": the checks look at the first bytes, the file is never parsed.
DUMMY_PDF = ("dummy-cv.pdf", b"%PDF-1.4\n% dummy CV for tests\n%%EOF\n", "application/pdf")


@pytest.fixture(autouse=True)
def cv_dir(tmp_path: Path) -> Iterator[Path]:
    """Every test stores CVs in its own temporary folder, never in artifacts/."""
    folder = tmp_path / "cvs"
    app.dependency_overrides[get_cv_dir] = lambda: folder
    yield folder
    app.dependency_overrides.pop(get_cv_dir, None)


def _job(n: int) -> Job:
    return Job(
        req_id=f"REQ-000{n}",
        title=f"Test data role ({n} questions)",
        role=Role.DATA,
        experience="1 - 3 years",
        location="Remote",
        posted_at=date(2026, 12, n),
        apply_before=date(2026, 12, 31),
        num_questions=n,
        description=("Write SQL",),
    )


CLOSED = _job(9).model_copy(update={"apply_before": date(2026, 12, 1)})  # closed before TODAY
TEST_JOBS = JobBoard(version=1, note="test", jobs=(*(_job(n) for n in (1, 2, 3)), CLOSED))
TODAY = date(2026, 12, 10)


@pytest.fixture
def client(db: Session, fake_store: VectorStore, masker: Masker) -> Iterator[TestClient]:
    for username, name in (("panel.asha", "Asha (dummy)"), ("panel.ben", "Ben (dummy)")):
        create_panelist(db, username, name, PASSWORD)
        for job in TEST_JOBS.jobs:  # both review every test position (P04 assignments)
            assign(db, username, job.req_id)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_store] = lambda: fake_store
    app.dependency_overrides[get_masker_dep] = lambda: masker
    app.dependency_overrides[get_llm] = lambda: FakeLLMClient([grounded_reply(4)] * 10)
    app.dependency_overrides[get_jobs] = lambda: TEST_JOBS
    app.dependency_overrides[today] = lambda: TODAY
    app.dependency_overrides[get_schedule] = lambda: None  # score inline: results are ready
    yield candidate_client()
    app.dependency_overrides.clear()


# Candidate routes: GET /sessions/{id}, GET /sessions/{id}/next, POST /sessions/{id}/answers.
_CANDIDATE_PATH = re.compile(r"^/sessions/([^/]+)(?:/next|/answers)?$")


def candidate_client() -> TestClient:
    """A TestClient that acts like the browser for candidates: it keeps each new session's
    candidate token and sends it on that session's candidate routes only. Panel routes keep
    whatever Authorization header the test passes. Tests of the token itself use a plain
    TestClient(app)."""
    tokens: dict[str, str] = {}

    def remember(response: Response) -> None:
        request = response.request
        if request.method == "POST" and request.url.path == "/sessions":
            response.read()
            if response.status_code == 201:
                body = response.json()
                tokens[body["session_id"]] = body["candidate_token"]

    def attach(request: Request) -> None:
        match = _CANDIDATE_PATH.match(request.url.path)
        if match and match.group(1) in tokens:
            request.headers["Authorization"] = f"Bearer {tokens[match.group(1)]}"

    client = TestClient(app)
    client.event_hooks = {"request": [attach], "response": [remember]}
    return client


def _sign_in(client: TestClient, username: str) -> dict[str, str]:
    r = client.post("/panel/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def panel(client: TestClient) -> dict[str, str]:
    """Auth headers for the dummy panelist Asha."""
    return _sign_in(client, "panel.asha")


def _apply(
    client: TestClient,
    body: dict,  # type: ignore[type-arg]
    cv: tuple[str, bytes, str] = DUMMY_PDF,
) -> Response:
    """POST /sessions as the browser sends it: the application JSON plus the CV file."""
    return client.post("/sessions", data={"application": json.dumps(body)}, files={"cv": cv})


def _start(client: TestClient, n: int = 2) -> str:
    """Apply for the test position REQ-000n (a data role with n questions)."""
    r = _apply(client, {"req_id": f"REQ-000{n}", "candidate": CANDIDATE})
    assert r.status_code == 201, r.text
    return str(r.json()["session_id"])


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_full_flow_over_http(client: TestClient, panel: dict[str, str]) -> None:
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
    report = client.get(f"/sessions/{sid}/report", headers=panel).json()
    assert report["summary"]["questions_answered"] == 2
    assert "human panel" in report["notice"]
    assert all(q["human_scores"] == [] for q in report["questions"])  # only people fill these
    assert report["summary"]["human_scored_items"] == 0
    assert all(i["accepted"] for q in report["questions"] for i in q["items"])


@pytest.mark.parametrize(
    "body",
    [
        {"role": "data"},  # the old shape: the role now comes from the position
        {"req_id": "REQ-0002"},  # no form
        # the number of questions is set by the position, not the candidate
        {"req_id": "REQ-0002", "candidate": CANDIDATE, "num_questions": 10},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "email": "not-an-email"}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "phone": "call me"}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "first_name": "   "}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "first_name": "<b>x</b>"}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "experience": "lots"}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "message": "x" * 1001}},
        {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "extra": True}},
    ],
)
def test_bad_session_request_422(client: TestClient, body: dict) -> None:  # type: ignore[type-arg]
    r = _apply(client, body)
    assert r.status_code == 422
    assert "not-an-email" not in r.text and "call me" not in r.text  # no submitted values echoed


def test_unknown_position_404(client: TestClient) -> None:
    r = _apply(client, {"req_id": "REQ-9999", "candidate": CANDIDATE})
    assert r.status_code == 404
    assert r.json()["error"] == "job_not_found"


def test_closed_position_is_not_listed_and_refuses_applications(client: TestClient) -> None:
    assert "REQ-0009" not in [j["req_id"] for j in client.get("/jobs").json()]
    r = _apply(client, {"req_id": "REQ-0009", "candidate": CANDIDATE})
    assert r.status_code == 409
    assert r.json()["error"] == "job_closed"


def test_jobs_list_and_detail(client: TestClient) -> None:
    jobs = client.get("/jobs").json()
    assert [j["req_id"] for j in jobs] == ["REQ-0003", "REQ-0002", "REQ-0001"]  # newest first
    detail = client.get("/jobs/REQ-0002").json()
    assert detail["job"]["title"] == "Test data role (2 questions)"
    assert detail["prep_topics"] and all(t["concepts"] for t in detail["prep_topics"])
    missing = client.get("/jobs/REQ-9999")
    assert missing.status_code == 404 and missing.json()["error"] == "job_not_found"


def test_application_stored_for_panel_only(client: TestClient, panel: dict[str, str]) -> None:
    sid = _start(client)
    _answer_one(client, sid)
    candidate_view = client.get(f"/sessions/{sid}").text
    assert "test.candidate@example.com" not in candidate_view
    report = client.get(f"/sessions/{sid}/report", headers=panel).json()
    assert report["candidate"]["email"] == "test.candidate@example.com"
    assert report["candidate"]["job_title"] == "Test data role (2 questions)"
    row = next(r for r in client.get("/sessions", headers=panel).json() if r["session_id"] == sid)
    assert row["candidate_name"] == "Dummyfirst Dummylast"


def test_application_never_reaches_the_llm(
    db: Session, fake_store: VectorStore, masker: Masker
) -> None:
    llm = FakeLLMClient([grounded_reply(4)] * 5)
    app.dependency_overrides.update(
        {
            get_db: lambda: db,
            get_store: lambda: fake_store,
            get_masker_dep: lambda: masker,
            get_llm: lambda: llm,
            get_jobs: lambda: TEST_JOBS,
            today: lambda: TODAY,
            get_schedule: lambda: None,
        }
    )
    try:
        client = candidate_client()
        sid = _start(client)
        _answer_one(client, sid)
    finally:
        app.dependency_overrides.clear()
    assert llm.calls
    sent = str(llm.calls)
    for value in CANDIDATE.values():
        assert value not in sent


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


def test_unknown_session_404(client: TestClient, panel: dict[str, str]) -> None:
    for r in (
        client.get("/sessions/nope/next"),
        client.get("/sessions/nope"),
        client.get("/sessions/nope/report", headers=panel),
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


def test_report_needs_only_the_database(client: TestClient, panel: dict[str, str]) -> None:
    sid = _start(client)

    def no_index() -> None:
        raise AssertionError("the report must not load the vector store")

    app.dependency_overrides[get_store] = no_index
    r = client.get(f"/sessions/{sid}/report", headers=panel)
    assert r.status_code == 200
    assert r.json()["summary"]["questions_answered"] == 0


# ---- panel sign-in and human scores ------------------------------------------------------------


def _answer_one(client: TestClient, sid: str) -> str:
    qid = client.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    r = client.post(
        f"/sessions/{sid}/answers", json={"qid": qid, "answer": "Window functions keep all rows."}
    )
    assert r.status_code == 200, r.text
    return str(qid)


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer not-a-real-token"}, {"X-Panel-Token": "old-style"}]
)
def test_panel_routes_need_a_sign_in(client: TestClient, headers: dict[str, str]) -> None:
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


def test_candidate_session_info_has_no_scores(client: TestClient) -> None:
    sid = _start(client, n=3)
    body = client.get(f"/sessions/{sid}").json()
    assert body == {"session_id": sid, "role": "data", "num_questions": 3, "status": "active"}


def test_session_list_for_panel(client: TestClient, panel: dict[str, str]) -> None:
    sid = _start(client)
    _answer_one(client, sid)
    rows = client.get("/sessions", headers=panel).json()
    row = next(r for r in rows if r["session_id"] == sid)
    assert row["questions_answered"] == 1 and row["num_questions"] == 2


def test_human_scores_round_trip(client: TestClient, panel: dict[str, str]) -> None:
    sid = _start(client)
    qid = _answer_one(client, sid)
    rid = f"{qid}-r1"
    r = client.put(
        f"/sessions/{sid}/human-scores",
        json={"scores": [{"rubric_id": rid, "score": 3}]},
        headers=panel,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"human_scores": {rid: 3}}
    report = client.get(f"/sessions/{sid}/report", headers=panel).json()
    assert report["questions"][0]["human_scores"] == [
        {"rubric_id": rid, "panelist": "Asha (dummy)", "score": 3, "mine": True}
    ]
    assert report["summary"]["human_scored_items"] == 1

    cleared = client.put(
        f"/sessions/{sid}/human-scores",
        json={"scores": [{"rubric_id": rid, "score": None}]},
        headers=panel,
    )
    assert cleared.json() == {"human_scores": {}}


@pytest.mark.parametrize(
    "score_item",
    [
        ({"rubric_id": "data-sql-999-r1", "score": 3}, "invalid_human_score"),  # not this session
        ({"rubric_id": "QID-r1", "score": 6}, "invalid_request"),  # out of range
        ({"rubric_id": "QID-r1", "score": True}, "invalid_request"),  # not an int
        ({"rubric_id": "QID-r1", "score": 3.0}, "invalid_request"),  # not an int
        ({"rubric_id": "QID-r1", "score": 3, "note": "x"}, "invalid_request"),  # unknown field
    ],
)
def test_bad_human_scores_rejected(
    client: TestClient, panel: dict[str, str], score_item: tuple[dict[str, object], str]
) -> None:
    sid = _start(client)
    qid = _answer_one(client, sid)
    raw, code = score_item
    item = {**raw, "rubric_id": str(raw["rubric_id"]).replace("QID", qid)}
    r = client.put(f"/sessions/{sid}/human-scores", json={"scores": [item]}, headers=panel)
    assert r.status_code == 422
    assert r.json()["error"] == code


def test_human_scores_update_batch_and_duplicates(
    client: TestClient, panel: dict[str, str]
) -> None:
    sid = _start(client)
    qid = _answer_one(client, sid)
    r1, r2 = f"{qid}-r1", f"{qid}-r2"

    def put(scores: list[dict[str, object]]) -> Response:
        return client.put(f"/sessions/{sid}/human-scores", json={"scores": scores}, headers=panel)

    assert put([{"rubric_id": r1, "score": 3}, {"rubric_id": r2, "score": 1}]).status_code == 200
    # updating an existing score goes through the upsert, not a second insert
    assert put([{"rubric_id": r1, "score": 4}, {"rubric_id": r2, "score": None}]).json() == {
        "human_scores": {r1: 4}
    }
    dup = put([{"rubric_id": r1, "score": 2}, {"rubric_id": r1, "score": 5}])
    assert dup.status_code == 422 and dup.json()["error"] == "invalid_human_score"


def test_human_scores_cannot_cross_sessions(client: TestClient, panel: dict[str, str]) -> None:
    sid_a = _start(client)
    qid = _answer_one(client, sid_a)
    sid_b = _start(client)  # same question bank, but nothing answered yet
    r = client.put(
        f"/sessions/{sid_b}/human-scores",
        json={"scores": [{"rubric_id": f"{qid}-r1", "score": 3}]},
        headers=panel,
    )
    assert r.status_code == 422


def test_session_list_paginates(client: TestClient, panel: dict[str, str]) -> None:
    for _ in range(3):
        _start(client)
    assert len(client.get("/sessions?limit=2", headers=panel).json()) == 2
    assert client.get("/sessions?limit=0", headers=panel).status_code == 422


def test_cors_allows_the_authorization_header(client: TestClient) -> None:
    r = client.options(
        "/sessions",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert r.status_code == 200
    assert "authorization" in r.headers.get("access-control-allow-headers", "").lower()


# ---- sign-in, sign-out, per-panelist scores ------------------------------------------------


def test_login_failures_look_the_same(client: TestClient) -> None:
    wrong_password = client.post(
        "/panel/login", json={"username": "panel.asha", "password": "not-the-password"}
    )
    unknown_user = client.post(
        "/panel/login", json={"username": "panel.nobody", "password": "not-the-password"}
    )
    for r in (wrong_password, unknown_user):
        assert r.status_code == 401
        assert r.json() == {"error": "login_failed", "message": "username or password is incorrect"}


def test_login_response_is_not_cached(client: TestClient) -> None:
    r = client.post("/panel/login", json={"username": "panel.asha", "password": PASSWORD})
    assert r.headers["cache-control"] == "no-store"


def test_disabled_panelist_loses_access(
    client: TestClient, db: Session, panel: dict[str, str]
) -> None:
    set_active(db, "panel.asha", False)
    assert client.get("/sessions", headers=panel).status_code == 401


def test_me_and_logout(client: TestClient, panel: dict[str, str]) -> None:
    me = client.get("/panel/me", headers=panel)
    assert me.json() == {"username": "panel.asha", "display_name": "Asha (dummy)"}
    assert client.post("/panel/logout", headers=panel).status_code == 204
    after = client.get("/sessions", headers=panel)
    assert after.status_code == 401 and after.json()["error"] == "panel_auth_required"


def test_each_panelist_scores_separately(client: TestClient, panel: dict[str, str]) -> None:
    sid = _start(client)
    rid = f"{_answer_one(client, sid)}-r1"
    ben = _sign_in(client, "panel.ben")
    url = f"/sessions/{sid}/human-scores"
    client.put(url, json={"scores": [{"rubric_id": rid, "score": 3}]}, headers=panel)
    ben_saved = client.put(url, json={"scores": [{"rubric_id": rid, "score": 5}]}, headers=ben)
    assert ben_saved.json() == {"human_scores": {rid: 5}}  # Ben sees only his own here

    # Ben clearing his score leaves Asha's untouched
    client.put(url, json={"scores": [{"rubric_id": rid, "score": None}]}, headers=ben)
    client.put(url, json={"scores": [{"rubric_id": rid, "score": 2}]}, headers=ben)

    as_asha = client.get(f"/sessions/{sid}/report", headers=panel).json()["questions"][0]
    assert sorted((h["panelist"], h["score"], h["mine"]) for h in as_asha["human_scores"]) == [
        ("Asha (dummy)", 3, True),
        ("Ben (dummy)", 2, False),
    ]
    as_ben = client.get(f"/sessions/{sid}/report", headers=ben).json()["questions"][0]
    assert {h["panelist"]: h["mine"] for h in as_ben["human_scores"]} == {
        "Asha (dummy)": False,
        "Ben (dummy)": True,
    }


# ---- CV upload ------------------------------------------------------------------------------


def _docx_bytes() -> bytes:
    """A minimal dummy .docx: a zip holding word/document.xml (never parsed by the app)."""
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:document>dummy CV</w:document>")
    return buf.getvalue()


APPLY_2 = {"req_id": "REQ-0002", "candidate": CANDIDATE}


def _session_count(client: TestClient, panel: dict[str, str]) -> int:
    return len(client.get("/sessions", headers=panel).json())


def test_cv_pdf_and_docx_are_stored(
    client: TestClient, panel: dict[str, str], cv_dir: Path
) -> None:
    docx = ("dummy-cv.docx", _docx_bytes(), "application/octet-stream")
    for cv, kind in ((DUMMY_PDF, "pdf"), (docx, "docx")):
        r = _apply(client, APPLY_2, cv=cv)
        assert r.status_code == 201, r.text
        sid = r.json()["session_id"]
        assert (cv_dir / f"{sid}.{kind}").read_bytes() == cv[1]
        report = client.get(f"/sessions/{sid}/report", headers=panel).json()
        assert report["candidate"]["cv"] == {
            "filename": cv[0],
            "kind": kind,
            "size": len(cv[1]),
        }


@pytest.mark.parametrize(
    ("cv", "status", "code"),
    [
        (("big.pdf", b"%PDF-" + b"x" * (2 * 1024 * 1024), "application/pdf"), 413, "cv_too_large"),
        (("renamed.pdf", b"just some text, not a PDF", "application/pdf"), 415, "cv_type"),
        (("cv.docx", b"%PDF-1.4 a pdf with the wrong name", "application/pdf"), 415, "cv_type"),
        (("cv.pdf", b"PK\x03\x04 not really a zip", "application/pdf"), 415, "cv_type"),
        (("cv.exe", b"MZ\x90\x00", "application/octet-stream"), 415, "cv_type"),
    ],
)
def test_bad_cv_is_refused_and_creates_nothing(
    client: TestClient,
    panel: dict[str, str],
    cv_dir: Path,
    cv: tuple[str, bytes, str],
    status: int,
    code: str,
) -> None:
    before = _session_count(client, panel)
    r = _apply(client, APPLY_2, cv=cv)
    assert r.status_code == status
    assert r.json()["error"] == code
    assert _session_count(client, panel) == before
    assert not cv_dir.exists() or not any(cv_dir.iterdir())


def test_cv_is_required(client: TestClient) -> None:
    r = client.post("/sessions", data={"application": json.dumps(APPLY_2)})
    assert r.status_code == 422
    assert "cv" in r.json()["message"]


def test_bad_application_json_is_422_without_values(client: TestClient) -> None:
    r = client.post("/sessions", data={"application": "{not json"}, files={"cv": DUMMY_PDF})
    assert r.status_code == 422 and r.json()["error"] == "invalid_request"
    bad = {"req_id": "REQ-0002", "candidate": {**CANDIDATE, "email": "not-an-email"}}
    r = _apply(client, bad)
    assert r.status_code == 422
    assert "application.candidate.email" in r.json()["message"]
    assert "not-an-email" not in r.text


def test_unsafe_cv_filename_is_cleaned(client: TestClient, panel: dict[str, str]) -> None:
    r = _apply(client, APPLY_2, cv=("../../etc/x.pdf", DUMMY_PDF[1], "application/pdf"))
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    report = client.get(f"/sessions/{sid}/report", headers=panel).json()
    assert report["candidate"]["cv"]["filename"] == "x.pdf"


def test_cv_download_needs_sign_in_and_is_an_attachment(
    client: TestClient, panel: dict[str, str]
) -> None:
    sid = _start(client)
    assert client.get(f"/sessions/{sid}/cv").status_code == 401
    r = client.get(f"/sessions/{sid}/cv", headers=panel)
    assert r.status_code == 200
    assert r.content == DUMMY_PDF[1]
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment")
    assert "dummy-cv.pdf" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_replaced_cv_is_refused(client: TestClient, panel: dict[str, str], cv_dir: Path) -> None:
    sid = _start(client)
    (cv_dir / f"{sid}.pdf").write_bytes(b"x" * len(DUMMY_PDF[1]))
    response = client.get(f"/sessions/{sid}/cv", headers=panel)
    assert response.status_code == 500
    assert response.json()["error"] == "cv_integrity"


def test_cv_download_unknown_session_404(client: TestClient, panel: dict[str, str]) -> None:
    for sid in ("0" * 32, "..%2F..%2Fetc", "not-a-session"):
        r = client.get(f"/sessions/{sid}/cv", headers=panel)
        assert r.status_code == 404, sid


def test_cv_never_reaches_the_llm(db: Session, fake_store: VectorStore, masker: Masker) -> None:
    llm = FakeLLMClient([grounded_reply(4)] * 5)
    app.dependency_overrides.update(
        {
            get_db: lambda: db,
            get_store: lambda: fake_store,
            get_masker_dep: lambda: masker,
            get_llm: lambda: llm,
            get_jobs: lambda: TEST_JOBS,
            today: lambda: TODAY,
            get_schedule: lambda: None,
        }
    )
    try:
        client = candidate_client()
        sid = _start(client)
        _answer_one(client, sid)
    finally:
        for dep in (get_db, get_store, get_masker_dep, get_llm, get_jobs, today, get_schedule):
            app.dependency_overrides.pop(dep, None)
    assert llm.calls
    sent = str(llm.calls)
    assert "dummy CV for tests" not in sent and "dummy-cv.pdf" not in sent


def test_huge_upload_is_refused_from_its_content_length(client: TestClient) -> None:
    """Refused before the body is read, so nothing that large is ever stored."""
    r = client.post(
        "/sessions",
        content=b"x",
        headers={"Content-Type": "multipart/form-data; boundary=x", "Content-Length": "999999999"},
    )
    assert r.status_code == 413 and r.json()["error"] == "cv_too_large"


def test_empty_cv_is_refused(client: TestClient) -> None:
    r = _apply(client, APPLY_2, cv=("cv.pdf", b"", "application/pdf"))
    assert r.status_code == 415


def test_cv_download_404_when_the_file_is_gone(
    client: TestClient, panel: dict[str, str], cv_dir: Path
) -> None:
    sid = _start(client)
    (cv_dir / f"{sid}.pdf").unlink()
    r = client.get(f"/sessions/{sid}/cv", headers=panel)
    assert r.status_code == 404 and r.json()["error"] == "cv_not_found"


def test_non_ascii_cv_filename_downloads(client: TestClient, panel: dict[str, str]) -> None:
    r = _apply(client, APPLY_2, cv=("Résumé dummy.pdf", DUMMY_PDF[1], "application/pdf"))
    sid = r.json()["session_id"]
    d = client.get(f"/sessions/{sid}/cv", headers=panel)
    assert d.status_code == 200
    assert "filename*=utf-8''R%C3%A9sum%C3%A9%20dummy.pdf" in d.headers["content-disposition"]


def test_upload_without_content_length_is_refused(client: TestClient) -> None:
    def chunks():  # a generator body is sent chunked, with no Content-Length
        yield b"x"

    r = client.post(
        "/sessions",
        content=chunks(),
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 411


def test_chunked_body_without_length_is_refused_on_every_route(client: TestClient) -> None:
    """A chunked body has no length to check; refuse it before it is read into memory."""

    def chunks():
        yield b'{"username": "a", "password": "b"}'

    r = client.post("/panel/login", content=chunks(), headers={"Content-Type": "application/json"})
    assert r.status_code == 411
    assert r.json()["error"] == "length_required"
