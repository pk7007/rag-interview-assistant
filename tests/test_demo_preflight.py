"""Local files and mocked HTTP only. No demo services or candidate records needed."""

import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.kb.ingest import bank_to_records, ingest
from app.kb.schema import QuestionBank
from app.retrieval.embedder import FakeEmbedder
from app.retrieval.store import VectorStore
from scripts import demo_preflight as checks


def test_checks_pinned_chroma_catalog_without_modifying_it(
    tmp_path: Path, real_bank: QuestionBank, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedder = FakeEmbedder()
    settings = replace(get_settings(), chroma_dir=tmp_path, embed_model=embedder.name)
    store = VectorStore(tmp_path, embedder, settings.collection_name)
    try:
        n = ingest(real_bank, store)
    finally:
        store._client.close()
    path = tmp_path / "chroma.sqlite3"
    before = path.read_bytes()
    assert f"{n} matching IDs" in checks.check_index(settings)
    with pytest.raises(checks.PreflightFailure, match="embedding model"):
        checks.check_index(replace(settings, embed_model="other"))
    monkeypatch.setattr(checks, "bank_fingerprint", lambda _: "stale")
    with pytest.raises(checks.PreflightFailure, match="fingerprint"):
        checks.check_index(settings)
    assert path.read_bytes() == before


def test_missing_index_does_not_create_storage(tmp_path: Path) -> None:
    with pytest.raises(checks.PreflightFailure, match="index missing"):
        checks.check_index(replace(get_settings(), chroma_dir=tmp_path))
    assert not list(tmp_path.iterdir())


def test_incomplete_index(tmp_path: Path, real_bank: QuestionBank) -> None:
    embedder = FakeEmbedder()
    settings = replace(get_settings(), chroma_dir=tmp_path, embed_model=embedder.name)
    store = VectorStore(tmp_path, embedder, settings.collection_name)
    try:
        store.rebuild(bank_to_records(real_bank)[:-1], bank_hash=checks.bank_fingerprint(real_bank))
        with pytest.raises(checks.PreflightFailure, match="IDs"):
            checks.check_index(settings)
    finally:
        store._client.close()


def test_panel_preflight_requires_active_assignment(tmp_path: Path) -> None:
    path = tmp_path / "panel demo.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        checks.check_assignments(path)
    assert not path.exists()
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE panelist(id INTEGER, active INTEGER);"
            "CREATE TABLE panelassignment(panelist_id INTEGER);"
            "INSERT INTO panelist VALUES (1,0),(2,1);"
            "INSERT INTO panelassignment VALUES (1);"
        )
        with pytest.raises(checks.PreflightFailure, match="No active reviewer"):
            checks.check_assignments(path)
        db.execute("INSERT INTO panelassignment VALUES (2)")
        db.commit()
    assert checks.check_assignments(path).startswith("1 position")


def test_ollama_local_inventory_only() -> None:
    settings = replace(get_settings(), ollama_host="http://127.0.0.1:11434", ollama_model="demo")

    def inventory(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "demo:latest"}]})

    with httpx.Client(transport=httpx.MockTransport(inventory)) as client:
        assert "demo:latest" in checks.check_model(client, settings)
        with pytest.raises(checks.PreflightFailure, match="missing"):
            checks.check_model(client, replace(settings, ollama_model="other"))
        with pytest.raises(checks.PreflightFailure, match="loopback"):
            checks.check_model(client, replace(settings, ollama_host="https://example.org"))


def test_live_ui_checks_its_api_proxy() -> None:
    def proxy(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(200, text="<title>Interview Beacon</title>")
        if request.url.path == "/api/health":
            return httpx.Response(200, json={"status": "ok"})
        assert request.url.path == "/api/openapi.json"
        return httpx.Response(200, json={"info": {"title": "Other API"}})

    with (
        httpx.Client(transport=httpx.MockTransport(proxy)) as client,
        pytest.raises(checks.PreflightFailure, match="schema"),
    ):
        checks.check_ui(client)


def test_offline_checks_assets_without_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(checks, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(checks, "get_settings", lambda: None)
    monkeypatch.setattr(checks, "check_index", lambda _: "ok")
    monkeypatch.setattr(checks.httpx, "Client", lambda **kw: pytest.fail("HTTP in offline mode"))
    monkeypatch.setattr(sys, "argv", ["demo_preflight", "--offline"])
    dist = tmp_path / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<script src="/assets/app.js"></script>')
    assert checks.main() == 1
    (dist / "assets" / "app.js").write_text("console.log('ok')")
    assert checks.main() == 0
    assert "SKIP  Live" in capsys.readouterr().out
