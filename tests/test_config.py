"""Settings safety checks."""

from __future__ import annotations

import pytest

from app.config import _local_llm_host
from app.errors import ConfigError


@pytest.mark.parametrize(
    "host",
    ["http://127.0.0.1:11434", "http://localhost:11434", "localhost:11434", "http://[::1]:1"],
)
def test_local_llm_hosts_are_allowed(host: str) -> None:
    assert _local_llm_host(host) == host


def test_remote_llm_host_is_refused_without_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BEACON_ALLOW_REMOTE_LLM", raising=False)
    with pytest.raises(ConfigError):
        _local_llm_host("http://llm.example.com:11434")


def test_remote_llm_host_allowed_with_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BEACON_ALLOW_REMOTE_LLM", "1")
    assert _local_llm_host("http://10.0.0.5:11434") == "http://10.0.0.5:11434"
