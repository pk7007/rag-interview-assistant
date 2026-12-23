"""Panel search must remove private terms before any retrieval path runs."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import api_panel, search_limit
from app.api import app
from app.errors import MaskingError, SearchLimitError
from app.masking import Masker
from tests.test_answer_search import index, search_client  # noqa: F401
from tests.test_api import client, panel  # noqa: F401


def test_query_is_masked_before_retrieval(
    search_client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    search = Mock(return_value=[])
    monkeypatch.setattr(api_panel, "search_answers", search)
    for query in ("Kafka dummy@example.com", "dummy@example.com"):
        response = search_client.post("/search/answers", json={"q": query}, headers=panel)
        assert response.status_code == 200 and response.json() == []
    search.assert_called_once()
    assert search.call_args.args[2] == "Kafka"


def test_masking_failure_skips_retrieval(
    search_client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    search = Mock(return_value=[])
    monkeypatch.setattr(api_panel, "search_answers", search)
    monkeypatch.setattr(Masker, "mask", Mock(side_effect=MaskingError("offline")))
    response = search_client.post("/search/answers", json={"q": "Kafka"}, headers=panel)
    assert response.status_code == 503
    search.assert_not_called()


def test_search_limit_is_per_panelist_and_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    budget = search_limit.SearchBudget(limit=1)
    monkeypatch.setattr(search_limit, "monotonic", lambda: 10)
    budget.consume(1)
    budget.consume(2)
    with pytest.raises(SearchLimitError):
        budget.consume(1)
    monkeypatch.setattr(search_limit, "monotonic", lambda: 70)
    budget.consume(1)


def test_search_budget_returns_429(
    search_client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state, "search_budget", search_limit.SearchBudget(limit=1))
    for status in (200, 429):
        response = search_client.post("/search/answers", json={"q": "Kafka"}, headers=panel)
        assert response.status_code == status
