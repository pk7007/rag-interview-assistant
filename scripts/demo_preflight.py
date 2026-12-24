"""Read-only checks for the local dummy demo. Run python -m scripts.demo_preflight.

--offline checks the bank, index metadata and built frontend without contacting services.
The default also checks the live servers and Ollama inventory without running inference.
"""

import argparse
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import httpx
from dotenv import load_dotenv

from app.config import PROJECT_ROOT, Settings, get_settings
from app.errors import BeaconError
from app.kb.loader import bank_fingerprint, load_bank

UI = "http://127.0.0.1:5173"
API = "http://127.0.0.1:8000"


class PreflightFailure(ValueError):
    pass


def check_index(settings: Settings) -> str:
    bank = load_bank(settings.bank_path)
    expected = {q.id for q in bank.questions} | {r.id for q in bank.questions for r in q.rubric}
    path = settings.chroma_dir / "chroma.sqlite3"
    if not path.is_file():
        raise PreflightFailure("Question index missing. Run python tasks.py ingest.")
    # The Chroma client may create or migrate storage on open. Use the pinned version's
    # SQLite catalog in read-only mode and restrict both queries to the bank collection.
    args = (settings.collection_name,)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        metadata = dict(
            db.execute(
                "SELECT m.key,m.str_value FROM collection_metadata m "
                "JOIN collections c ON m.collection_id=c.id WHERE c.name=?",
                args,
            )
        )
        actual = {
            row[0]
            for row in db.execute(
                "SELECT e.embedding_id FROM embeddings e JOIN segments s ON e.segment_id=s.id "
                "JOIN collections c ON s.collection=c.id WHERE c.name=?",
                args,
            )
        }
    if metadata.get("bank_sha256") != bank_fingerprint(bank):
        raise PreflightFailure(
            "Bank fingerprint differs or is missing. Check the index and re-ingest."
        )
    if metadata.get("embedder") != settings.embed_model:
        raise PreflightFailure("Index embedding model differs from configured model.")
    if expected != actual:
        raise PreflightFailure("The index does not contain the expected question and rubric IDs.")
    return f"{len(bank.questions)} questions, {len(actual)} matching IDs and matching fingerprint"


def check_build(dist: Path) -> str:
    html = (dist / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r'(?:src|href)="/assets/([\w.-]+\.(?:js|css))"', html)
    if not any(a.endswith(".js") for a in assets) or not all(
        (dist / "assets" / a).is_file() for a in assets
    ):
        raise PreflightFailure(
            "Frontend bundle incomplete. Run npm.cmd --prefix frontend run build."
        )
    return "Built HTML and referenced JS/CSS assets present"


def fetch(client: httpx.Client, url: str) -> httpx.Response:
    response = client.get(url)
    response.raise_for_status()
    return response


def check_model(client: httpx.Client, settings: Settings) -> str:
    host = settings.ollama_host
    url = httpx.URL(host if "://" in host else "http://" + host)
    if url.host not in ("127.0.0.1", "::1", "localhost") or url.userinfo:
        raise PreflightFailure("Preflight accepts only loopback Ollama URLs without credentials.")
    inventory = fetch(client, str(url.join("/api/tags"))).json()
    model = settings.ollama_model
    if ":" not in model.rsplit("/", 1)[-1]:
        model += ":latest"
    if model not in {item["name"] for item in inventory["models"]}:
        raise PreflightFailure("Configured model missing from local Ollama inventory.")
    return f"{model} installed (inference untested)"


def check_assignments(path: Path) -> str:
    """Check the configured demo DB without creating tables or reading candidate details."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        count = db.execute(
            "SELECT COUNT(*) FROM panelassignment a JOIN panelist p ON p.id = a.panelist_id "
            "WHERE p.active = 1"
        ).fetchone()[0]
    if not count:
        raise PreflightFailure(
            "No active reviewer has an assignment. Check python tasks.py panelist list."
        )
    return f"{count} position assignment(s) for active reviewers"


def check_api(client: httpx.Client, base: str) -> str:
    if fetch(client, base + "/health").json() != {"status": "ok"}:
        raise PreflightFailure("Unexpected health response.")
    if fetch(client, base + "/openapi.json").json()["info"]["title"] != "Interview Beacon API":
        raise PreflightFailure("Unexpected API schema.")
    return f"Beacon API responding at {base}"


def check_ui(client: httpx.Client) -> str:
    if "<title>Interview Beacon</title>" not in fetch(client, UI).text:
        raise PreflightFailure("Unexpected frontend.")
    check_api(client, UI + "/api")
    return f"Frontend and API proxy responding at {UI}"


def run(label: str, check: Callable[[], str]) -> bool:
    try:
        message = check()
    except (
        BeaconError,
        OSError,
        sqlite3.Error,
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
    ) as e:
        # Do not echo response data, paths, credentials or configuration values on failure.
        reason = str(e) if isinstance(e, PreflightFailure) else type(e).__name__
        print(f"FAIL  {label}  {reason}")
        return False
    print(f"PASS  {label}  {message}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Skip all service checks")
    args = parser.parse_args()
    load_dotenv(PROJECT_ROOT / ".env")
    try:
        settings = get_settings()
    except (BeaconError, ValueError):
        print("FAIL  Configuration invalid. Check paths and local Ollama settings.")
        return 1
    checks = [
        run("Bank and index", lambda: check_index(settings)),
        run("Offline build", lambda: check_build(PROJECT_ROOT / "frontend" / "dist")),
    ]
    if args.offline:
        print("SKIP  Live API, frontend and Ollama checks (--offline)")
    else:
        with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
            checks += [
                run("Live API", lambda: check_api(client, API)),
                run("Live frontend", lambda: check_ui(client)),
                run("Panel access", lambda: check_assignments(settings.db_path)),
                run("Ollama", lambda: check_model(client, settings)),
            ]
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
