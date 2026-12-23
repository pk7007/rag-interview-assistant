"""P05: the per-server application limit and the CV-parsing switch."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import search_limit
from app.api import app
from app.config import get_settings
from app.deps import get_cv_parsing
from app.errors import ApplicationLimitError, ConfigError
from app.interview.models import InterviewSession
from app.search_limit import ApplicationBudget
from tests.test_api import APPLY_2, _apply, client, cv_dir, panel  # noqa: F401  (fixtures)
from tests.test_cv_extract import _docx
from tests.test_discovery import REQ, URL, signed  # noqa: F401  (fixture)


def test_budget_allows_the_limit_then_refuses_until_a_minute_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(search_limit, "monotonic", lambda: clock[0])
    budget = ApplicationBudget(limit=2)
    budget.consume()
    budget.consume()
    with pytest.raises(ApplicationLimitError):
        budget.consume()
    clock[0] += 60  # the oldest two leave the rolling minute
    budget.consume()


def test_application_over_the_limit_is_429_and_stores_nothing(
    client: TestClient,  # noqa: F811
    db: Session,
    cv_dir: Path,  # noqa: F811
) -> None:
    app.state.application_budget = ApplicationBudget(limit=1)
    assert _apply(client, APPLY_2).status_code == 201
    refused = _apply(client, APPLY_2)
    assert refused.status_code == 429
    assert refused.json()["error"] == "application_limit"
    assert len(db.exec(select(InterviewSession)).all()) == 1
    assert len(list(cv_dir.glob("*"))) == 1


def test_refused_applications_do_not_use_up_the_limit(client: TestClient) -> None:  # noqa: F811
    app.state.application_budget = ApplicationBudget(limit=1)
    unknown = _apply(client, {**APPLY_2, "req_id": "REQ-9999"})
    assert unknown.status_code == 404
    bad_cv = _apply(client, APPLY_2, ("cv.pdf", b"not a pdf", "application/pdf"))
    assert bad_cv.status_code == 415
    ok = _apply(client, APPLY_2)
    assert ok.status_code == 201  # the one slot was still free
    assert ok.headers["cache-control"] == "no-store"  # the body carries the token


@pytest.mark.parametrize(
    ("raw", "expected"), [("", 20), ("5", 5), ("0", None), ("-1", None), ("many", None)]
)
def test_applications_per_minute_setting(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: int | None
) -> None:
    monkeypatch.setenv("BEACON_APPLICATIONS_PER_MINUTE", raw)
    if expected is None:
        with pytest.raises(ConfigError):
            get_settings()
    else:
        assert get_settings().applications_per_minute == expected


@pytest.mark.parametrize(
    ("raw", "expected"), [("", True), ("1", True), ("on", True), ("0", False), ("off", False)]
)
def test_cv_parsing_setting(monkeypatch: pytest.MonkeyPatch, raw: str, expected: bool) -> None:
    monkeypatch.setenv("BEACON_CV_PARSING", raw)
    assert get_settings().cv_parsing is expected


def test_cv_parsing_setting_refuses_other_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_CV_PARSING", "maybe")
    with pytest.raises(ConfigError):
        get_settings()


def test_compare_skips_cvs_when_parsing_is_off(signed: TestClient) -> None:  # noqa: F811
    doc = _docx("<w:p><w:r><w:t>Write SQL with Python</w:t></w:r></w:p>")
    r = _apply(
        signed,
        {**REQ, "candidate": APPLY_2["candidate"]},
        ("cv.docx", doc, "application/octet-stream"),
    )
    assert r.status_code == 201, r.text
    app.dependency_overrides[get_cv_parsing] = lambda: False
    try:
        result = signed.post(URL, json=REQ).json()["results"][0]
    finally:
        app.dependency_overrides.pop(get_cv_parsing, None)
    assert result["cv_status"] == "unavailable"
    assert result["skills"] == []
    assert all(not e["source"].startswith("CV") for e in result["evidence"])
