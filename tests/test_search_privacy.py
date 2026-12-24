"""Panel free-text search (Compare, POST /search/candidates) masks before any retrieval and is
rate limited per panelist. Query masking itself is covered in tests/test_discovery.py."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import search_limit
from app.api import app
from app.deps import get_reranker
from app.errors import MaskingError, SearchLimitError
from app.masking import Masker
from app.retrieval.hybrid import FakeReranker
from app.retrieval.store import VectorStore
from tests.test_api import client, cv_dir, panel  # noqa: F401  (pytest fixtures)

URL = "/search/candidates"
REQ = {"req_id": "REQ-0001", "q": "Kafka"}


@pytest.fixture
def signed(client: TestClient, panel: dict[str, str]) -> TestClient:  # noqa: F811
    app.dependency_overrides[get_reranker] = FakeReranker
    client.headers.update(panel)
    return client


def test_masking_failure_skips_retrieval(
    signed: TestClient, fake_store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    embed = Mock()
    monkeypatch.setattr(fake_store.embedder, "embed", embed)
    monkeypatch.setattr(Masker, "mask", Mock(side_effect=MaskingError("offline")))
    assert signed.post(URL, json=REQ).status_code == 503
    embed.assert_not_called()


def test_search_limit_is_per_panelist_and_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    budget = search_limit.SearchBudget(limit=1)
    monkeypatch.setattr(search_limit, "monotonic", lambda: 10)
    budget.consume(1)
    budget.consume(2)
    with pytest.raises(SearchLimitError):
        budget.consume(1)
    monkeypatch.setattr(search_limit, "monotonic", lambda: 70)
    budget.consume(1)


def test_search_budget_returns_429(signed: TestClient) -> None:
    # Swapped by hand: monkeypatch's undo deletes attributes on Starlette's State object.
    original = app.state.search_budget
    app.state.search_budget = search_limit.SearchBudget(limit=1)
    try:
        for status in (200, 429):
            assert signed.post(URL, json=REQ).status_code == status
    finally:
        app.state.search_budget = original
