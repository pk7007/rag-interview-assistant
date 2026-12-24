"""Verified document -> masking -> signed-in passage retrieval -> manual shortlist."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api import app
from app.deps import get_reranker
from app.errors import MaskingError
from app.interview.discovery import match_passages, passages, skills_in
from app.masking import Masker
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.hybrid import FakeReranker
from app.retrieval.store import VectorStore
from tests.test_api import CANDIDATE, _apply, _sign_in, _start, client, cv_dir, panel  # noqa: F401
from tests.test_cv_extract import _docx, _pdf

URL = "/search/candidates"
REQ = {"req_id": "REQ-0001"}


@pytest.fixture
def signed(client: TestClient, panel: dict[str, str]) -> TestClient:  # noqa: F811
    app.dependency_overrides[get_reranker] = FakeReranker
    client.headers.update(panel)
    return client


def test_discovery_requires_sign_in(client: TestClient) -> None:  # noqa: F811
    assert client.get("/discovery/jobs").status_code == 401
    assert client.post(URL, json=REQ).status_code == 401


def test_matching_combines_only_masked_sources(
    signed: TestClient, fake_store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = signed.get("/discovery/jobs")
    assert jobs.headers["cache-control"] == "no-store"
    assert "REQ-0009" in {job["req_id"] for job in jobs.json()}
    _start(signed, 2)
    doc = _docx(
        "<w:p><w:r><w:t>Dummyfirst Dummylast test.candidate@example.com "
        "Write SQL with Python</w:t></w:r></w:p>"
    )
    sid = _apply(
        signed, {**REQ, "candidate": CANDIDATE}, ("cv.docx", doc, "application/octet-stream")
    ).json()["session_id"]
    qid = signed.get(f"/sessions/{sid}/next").json()["question"]["qid"]
    assert signed.post(
        f"/sessions/{sid}/answers", json={"qid": qid, "answer": "I write SQL for reporting."}
    ).is_success
    spy = Mock(wraps=fake_store.embedder.embed)
    monkeypatch.setattr(fake_store.embedder, "embed", spy)
    response = signed.post(URL, json=REQ)
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    assert page["total"] == 1 and page["requirements"] == ["Write SQL"]
    result = page["results"][0]
    assert result["cv_status"] == "ready" and "SQL" in result["skills"]
    assert [e["source"] for e in result["evidence"]] == ["CV line 1", "Answer 1"]
    assert "score" not in result and not result["shortlisted"]
    assert "@example.com" not in response.text
    assert signed.post(URL, json={**REQ, "q": "SQL other@example.com"}).json()["requirements"] == [
        "SQL"
    ]
    assert "Dummyfirst" not in str(spy.call_args_list)
    assert "@example.com" not in str(spy.call_args_list)
    spy.reset_mock()
    assert signed.post(URL, json={**REQ, "q": "other@example.com"}).json()["results"] == []
    spy.assert_not_called()


def test_shortlist_filter_unreadable_and_pagination(signed: TestClient) -> None:
    old = _start(signed, 1)
    sid = _apply(
        signed, {**REQ, "candidate": CANDIDATE}, ("cv.pdf", _pdf(), "application/pdf")
    ).json()["session_id"]
    page = signed.post(URL, json={**REQ, "q": "SQL"}).json()
    assert [r["session_id"] for r in page["results"]] == [sid, old]
    assert page["results"][0]["evidence"][0]["quote"] == "Python and SQL"
    assert page["results"][1]["cv_status"] == "unreadable"
    assert signed.post(URL, json={**REQ, "offset": 1}).json()["results"][0]["session_id"] == old
    assert signed.put(f"/shortlist/{sid}", json={"selected": True}).is_success
    filtered = {**REQ, "shortlisted_only": True}
    assert signed.post(URL, json=filtered).json()["total"] == 1
    other = _sign_in(signed, "panel.ben")
    assert signed.post(URL, json=filtered, headers=other).json()["total"] == 0
    assert signed.post(URL, json={**REQ, "q": "x" * 201}).status_code == 422
    assert signed.post(URL, json={"req_id": "REQ-9999"}).status_code == 404


def test_cv_masking_failure_blocks_retrieval(
    signed: TestClient, fake_store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _apply(signed, {**REQ, "candidate": CANDIDATE}, ("cv.pdf", _pdf(), "application/pdf"))
    original = Masker.mask

    def mask(self: Masker, text: str):
        if "Python" in text:
            raise MaskingError("offline")
        return original(self, text)

    monkeypatch.setattr(Masker, "mask", mask)
    spy = Mock()
    monkeypatch.setattr(fake_store.embedder, "embed", spy)
    assert signed.post(URL, json=REQ).status_code == 503
    spy.assert_not_called()


def test_terms_and_excerpt_limits() -> None:
    assert skills_in("C# .NET C++ JavaScript") == ["JavaScript", "C++", "C#", ".NET"]


def test_ordinary_words_do_not_earn_skill_badges() -> None:
    assert skills_in("We go through the rest of the git history and react quickly.") == []
    assert skills_in("Built REST APIs in Go with a React front end.") == ["React", "Go", "REST"]
    parts = passages("s", "CV", "<PERSON_1>\n" + "JavaScript " * 100)
    assert parts and all(len(p.quote) <= 360 for p in parts)
    assert not match_passages(["Java"], parts, FakeEmbedder(), FakeReranker())


def test_compare_distinguishes_partial_cv_and_timeout(
    signed: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import api_discovery

    _start(signed, 1)
    reader = Mock(return_value="SQL processing\n" * 101)
    monkeypatch.setattr(api_discovery, "extract_cv", reader)
    result = signed.post(URL, json=REQ).json()["results"][0]
    assert result["cv_limited"] and result["cv_status"] == "ready"
    reader.side_effect = api_discovery.ExtractionTimeout
    result = signed.post(URL, json=REQ).json()["results"][0]
    assert result["cv_status"] == "timeout"
    assert result["skills"] == []
