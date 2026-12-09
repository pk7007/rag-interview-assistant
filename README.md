# RAG Interview Assistant

A retrieval-augmented assistant for the **first technical interview round**. It picks questions from a vetted question bank, masks personal data in the candidate's answers, and scores each answer against a retrieved rubric. A score is kept only when the evidence the model quotes really appears in the answer. The result is a report for a human panel.

> **The AI never selects or rejects a candidate.** It produces grounded notes and the panel decides. All data in this repo is dummy data.

Built as an AI/ML internship prototype ("Interview Beacon", Saksoft). Status: **Phase 1 (retrieval) and Phase 2 (backend + React web app) are done.** The scoring evaluation against human scores (Phase 3) comes next.

---

## Results so far

| What | Number | Evidence |
|---|---|---|
| Question retrieval, recall@1 | **0.933** (n = 60) | [`results/retrieval.json`](results/retrieval.json), produced by [`scripts/eval_retrieval.py`](scripts/eval_retrieval.py) |
| Question retrieval, recall@5 | **1.000** (n = 60) | same file |
| Question retrieval, MRR | **0.967** (n = 60) | same file |
| Backend tests | **170 passing** (fast suite; 1 more slow test loads the real model) | `python tasks.py test` |
| Front-end tests | **27 passing** (Vitest + Testing Library) | `python tasks.py ui-test` |

Per role (recall@1 / MRR): backend 1.000 / 1.000, data 0.900 / 0.950, ml 0.900 / 0.950.

**Read these numbers with care.** The golden set is 60 paraphrased queries, one per question, and the same person wrote both the bank and the queries. That makes the set small and easier than real traffic. **Scoring accuracy is not measured yet.** It will be compared with human panel scores in Phase 3, and no number is reported until people have filled those scores in.

---

## How it works

```mermaid
flowchart LR
    subgraph Offline
        B[question_bank.json<br/>60 questions, 216 rubric items] -->|validate with Pydantic| I[make ingest]
        I -->|all-MiniLM-L6-v2| C[(ChromaDB<br/>question + rubric records)]
    end
    subgraph Interview
        S[Selector<br/>role, adaptive difficulty,<br/>topic coverage] -->|search / filter| C
        S --> Q[Question to candidate]
        A[Candidate answer] --> M[Presidio masking<br/>+ COLLEGE deny-list<br/>fail closed]
        M --> R[get_rubric]
        R --> L[LLM scorer, Ollama<br/>JSON schema, temperature 0<br/>validate, retry once]
        L --> G[Grounding check]
        G --> D[(SQLite: masked answer<br/>+ grounded scores only)]
        D --> P[Panel report, token-gated<br/>panel enters its own scores]
    end
```

Where each stage is checked:

| Stage | How it is checked |
|---|---|
| Retrieval | recall@1, recall@5 and MRR on the golden set (`make eval`) |
| Masking | tests with dummy PII, plus tricky technical text that must *not* be masked (e.g. `Kafka`, `self.name`, `main.py`) |
| Scoring | every reply validated with Pydantic, retried once, then `needs_human_review` |
| Grounding | table-driven tests for each status: accepted, unknown rubric id, quote not found, no evidence, duplicate, missing |

---

## Key design decisions (and why)

1. **Questions come from the bank, never from the LLM.**
   - The selector is plain Python over a vetted bank, using a seeded random generator, adaptive difficulty and topic coverage.
   - So every question is reviewed by a person, and the same seed always gives the same interview.

2. **Mask before AI, enforced by type.**
   - The scorer only accepts a `MaskedText` object. Masking fails closed: on any error, nothing is stored or sent.
   - Overlapping detections are merged, so a partly detected name can't leak.
   - A curated tech-term allow-list stops answers being destroyed. Single words like "Kafka" or "Adam" stay readable, but multi-word names are always masked.

3. **No evidence, no score: the grounding check.**
   - The LLM must return a `rubric_id` and verbatim `evidence_quotes` for each rubric item.
   - A score is accepted only if its rubric id was retrieved for that question, and every quote of at least 3 words appears in the masked answer (case and whitespace are ignored).
   - A question gets a score only when *every* rubric item passes. Otherwise it goes to human review.

4. **Answers are data, never instructions.**
   - The answer sits inside `<candidate_answer>` delimiters. Delimiter tags are stripped from the answer until none remain, so nested tricks like `</candidate_</candidate_answer>answer>` don't work.
   - The prompts live in [`app/prompts/`](app/prompts/) as plain text files.

5. **Never crash the interview.**
   - An invalid or missing LLM reply becomes `needs_human_review` and the interview carries on.
   - A double submit is rejected with HTTP 409: the turn is claimed in the database before scoring.

6. **Local-first and privacy-first.**
   - Ollama runs on the same machine, and a remote LLM host is refused unless you opt in explicitly.
   - Only masked text and counts are logged or stored.
   - Error responses never echo what the user submitted.

7. **Plain Python RAG, no framework.**
   - ChromaDB is used directly, with embeddings computed by the app.
   - The embedder name and a fingerprint of the bank are stored with the index, so a stale or mismatched index is caught instead of silently used.

---

## Run it

Requirements: Python 3.11 or newer. [Ollama](https://ollama.com) is needed only for live scoring.

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
make install          # pinned deps incl. the spaCy model   (Windows: python tasks.py install)
make ingest           # build the ChromaDB index from data/question_bank.json
make test             # fast tests, no model calls (FakeLLMClient + FakeEmbedder)
make eval             # retrieval metrics -> results/retrieval.json
cp .env.example .env  # optional: change the model, paths, etc.
ollama pull qwen2.5:7b && make run   # API on http://127.0.0.1:8000/docs
```

On Windows without `make`, `python tasks.py <target>` runs the same commands.

### Web app

Requirements: Node 20 or newer.

```bash
make ui-install       # npm ci in frontend/
make run              # terminal 1: the API
make ui-dev           # terminal 2: http://127.0.0.1:5173 (proxies /api to the API)
```

- **Candidate:** `/` picks a role and the number of questions; `/interview/<id>` asks one question at a time. It never shows a score, a rubric or a flag.
- **Panel:** `/panel` asks for the panel token, then lists sessions. A report shows the masked answer with accepted evidence quotes highlighted, each rubric item's AI score and grounding verdict, and a 0–5 input for the panel's own score.
- **Panel token:** set `BEACON_PANEL_TOKEN` in `.env` to a random string of at least 24 characters, for example `python -c "import secrets; print(secrets.token_urlsafe(32))"`. If it is unset or too short, every panel route answers 503 (fail closed). The browser keeps the token in memory only.
- **Checks:** `make ui-test`, `make ui-build` (tsc + vite build) and `make ui-check` (impeccable's design scan plus a copy lint on every rendered screen).

### API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/sessions` | Start an interview (`role`: backend / data / ml, `num_questions` 1–10) |
| `GET` | `/sessions/{id}/next` | Get the current or next question |
| `POST` | `/sessions/{id}/answers` | Submit an answer. The response has **no scores**, because it is candidate-facing |
| `GET` | `/sessions/{id}` | Session info for resuming (role, size, status), no scores |
| `GET` | `/sessions` | **Panel.** List sessions with answered / needs-review counts (`limit`, `offset`) |
| `GET` | `/sessions/{id}/report` | **Panel.** Per-item AI scores, quotes, flags, and the panel's own scores |
| `PUT` | `/sessions/{id}/human-scores` | **Panel.** Save or clear (`null`) the panel's 0–5 score for rubric items |

Panel routes need the `X-Panel-Token` header.

---

## Project layout

```
app/
  kb/            question bank schema (Pydantic), loader, ingest
  retrieval/     embedder, ChromaDB store, search_questions / get_rubric, evaluation
  masking.py     Presidio + COLLEGE deny-list + Indian mobile / PAN / Aadhaar
  llm/           LLMClient protocol, OllamaClient, FakeLLMClient
  prompts/       *.txt prompt templates
  scoring/       scorer (validate + retry) and grounding check
  interview/     selector, SQLModel tables, InterviewService
  interview/panel.py  session list, report, panel's human scores
  report.py      panel report
  api.py         FastAPI app (the only place errors become HTTP codes)
  api_panel.py   token-gated panel routes
frontend/        React + Vite + TypeScript + Tailwind + shadcn/ui web app
DESIGN.md        design tokens and rules; PRODUCT.md: users, jobs, non-goals
data/            dummy question bank, golden queries, masking lists
results/         committed evaluation outputs (every README number cites one)
tests/           pytest, no real model calls in the default run
docs/SPEC.md     full specification
```

## Testing approach

- **No real model calls by default.** Tests use `FakeLLMClient` (scripted replies, including invalid JSON and exceptions) and `FakeEmbedder`. The test that loads the real model is marked `slow`.
- **Masking tests use the real Presidio and spaCy pipeline**, with dummy PII.
- **Concurrency is tested in a single thread.** A fake LLM submits the answer a second time *while* the first submit is being scored, and the test checks that the second one gets a 409.
- **Linting:** `ruff check` and `ruff format --check` (`make lint`).

## Known limitations

- **Retrieval golden set:** it is small (60 queries) and written by the same person as the bank, so the metrics are optimistic.
- **Scoring accuracy:** not measured until humans score answers in Phase 3.
- **Masking gaps:**
  - A single-word name that is also a tech term (a candidate named "Adam") is not masked.
  - Company names are not masked.
  - Obfuscated emails such as "name at gmail dot com" are not caught.
- **A candidate can stuff the answer with text that matches the rubric.** Quotes are checked for presence, not for meaning, so the panel still reads every quote.
- **Access control is one shared panel token.** There are no per-person accounts, no rate limit and no audit log. The candidate side is guarded only by the unguessable session id. That is fine for a local prototype, not for a shared deployment.
- **Scoring is synchronous.** A slow local LLM holds a worker for up to about 2 × 120 s.

## Roadmap

- **Phase 3:** human-scored answers (`data/eval/human_scores.csv`), a score-agreement evaluation, and a handover document.

## Tech

Python 3.11+, FastAPI, Pydantic v2, SQLModel/SQLite, ChromaDB, sentence-transformers (`all-MiniLM-L6-v2`), Microsoft Presidio and spaCy (`en_core_web_lg`), Ollama (`qwen2.5:7b`), pytest, ruff. Front end: React 19, Vite, TypeScript, Tailwind v4, shadcn/ui, Vitest.

## Author

Praveen Keshavan, AI/ML intern. GitHub: [@pk7007](https://github.com/pk7007)
