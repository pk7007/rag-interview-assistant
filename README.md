# RAG Interview Assistant

[![CI](https://github.com/pk7007/rag-interview-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/pk7007/rag-interview-assistant/actions/workflows/ci.yml)

A retrieval-augmented assistant for the **first technical interview round**. It asks questions from a vetted question bank, masks personal data in the candidate's answers, scores each answer against a retrieved rubric with a local LLM, and keeps a score only when the evidence the model quotes really appears in the answer. The output is a report for a human panel.

> **The AI never selects or rejects a candidate.** It produces grounded notes; people decide. Every name, CV, job posting and answer in this repository is made-up sample data.

Built by Praveen Keshavan as an AI/ML internship prototype at Saksoft, for "Interview Beacon" (the app's working name). The prototype is complete; see [Project status](#project-status).

**Contents:** [Screenshots](#screenshots) · [Features](#features) · [Architecture](#architecture) · [Quick start](#quick-start) · [Configuration](#configuration) · [Testing](#testing) · [Evaluation](#evaluation) · [Design decisions](#design-decisions) · [API](#api) · [Project layout](#project-layout) · [Known limitations](#known-limitations) · [Documentation](#documentation)

---

## Screenshots

Captured from the running app on 24 December 2026, at the code that is now on `main`. All data shown is made up.

**Candidate portal: open positions.** Closed positions are hidden. Applying needs a short form and a PDF or Word CV.

<img src="docs/screenshots/01-open-positions.png" alt="Open positions page listing five sample job postings with experience, location and posted date" width="80%">

**Position details**, with the job description the candidate applies to.

<img src="docs/screenshots/02-position-details.png" alt="Position details page for a sample backend engineer role" width="80%">

**Panel evidence view.** The masked answer is on the left, with accepted quotes underlined. On the right, each rubric item shows the AI's 0–5 score, the quote it relied on, a one-line note, and a box for the panelist's own score.

<img src="docs/screenshots/03-evidence-audit.png" alt="Evidence view: masked answer beside three rubric items, each with an AI score, a supporting quote and the panelist's own score box" width="80%">

This screenshot also shows a masking defect: `copy.copy` and `copy.deepcopy` in the answer were read as web addresses and partly replaced with `<URL_1>` and `<URL_2>`. It is listed under [Known limitations](#known-limitations).

**A flagged item goes to a person.** The model's quote for the second rubric item ends with a full stop where the answer has a comma, so the grounding check as it was on 24 December did not accept it: that AI score was excluded, the question got no AI score, and it was marked for human review. Since 2 January the check forgives end punctuation and wrapping quote marks, so this quote would now be accepted; any other difference still sends the item to a person.

<img src="docs/screenshots/04-quote-not-found.png" alt="Report where one rubric item is marked QUOTE NOT FOUND and its AI score is excluded" width="80%">

**Candidates sorted by the job description.** Each JD bullet is a requirement matched to bank questions. Candidates with more requirements scored come first; flagged answers are not counted, and nobody is hidden.

<img src="docs/screenshots/05-candidates-by-jd.png" alt="Candidates page for a sample role showing JD performance, coverage and a per-requirement breakdown" width="100%">

---

## Features

- **Candidate portal:** open positions, job description, application form with CV upload (PDF or .docx, checked by content), revision topics, then a one-question-at-a-time interview. Candidate screens never show scores, rubrics or flags.
- **Question selection by rule, not by the LLM:** questions come only from the bank, chosen by role, adaptive difficulty and topic coverage with a seeded random generator, so every interview can be replayed.
- **PII masking before any model sees text:** Microsoft Presidio and spaCy, plus custom recognisers for college names, Indian mobile numbers, PAN and Aadhaar. Masking fails closed.
- **Grounded scoring:** a local LLM (Ollama) scores each rubric item against the bank's reference answer and returns a score, verbatim evidence quotes and a note. Replies are validated with Pydantic and retried once. A score counts only if its rubric id was retrieved for that question and every quote is found in the masked answer.
- **Background scoring:** submitting an answer returns in milliseconds; one worker thread scores answers in order, and the panel report fills in by itself.
- **Panel workspace:** individual sign-in per panelist (scrypt hashes, lockout, 8-hour tokens), position assignments, evidence view, each panelist's own scores, candidates sorted by job-description performance, CV and answer comparison, personal shortlists, scoring history and retry.
- **Data handling:** application details never reach the masker, the LLM, the embeddings or the logs; a purge command deletes an application everywhere.
- **Reproducible evaluation:** retrieval, scoring-run, latency and agreement scripts write `results/*.json` with the git commit and input fingerprints.

## Architecture

```mermaid
flowchart LR
    subgraph Offline
        B[question_bank.json<br/>60 questions, 216 rubric items] -->|validate with Pydantic| I[make ingest]
        I -->|all-MiniLM-L6-v2| C[(ChromaDB<br/>question + rubric records)]
    end
    subgraph Interview
        S[Selector<br/>role, adaptive difficulty,<br/>topic coverage] -->|metadata filter| C
        S --> Q[Question to candidate]
        A[Candidate answer] --> M[Presidio masking<br/>fail closed]
        M --> D[(SQLite<br/>masked answer only)]
        D --> W[Background worker]
        W --> R[Rubric + reference answer<br/>snapshot taken when asked]
        R --> L[LLM scorer, Ollama<br/>JSON schema, temperature 0<br/>validate, retry once]
        L --> G[Grounding check]
        G --> D
        D --> P[Panel report<br/>per-panelist sign-in]
    end
```

| Layer | Technology |
|---|---|
| API | FastAPI, Pydantic v2, SQLModel on SQLite |
| Retrieval | ChromaDB, sentence-transformers `all-MiniLM-L6-v2`, BM25 + vector fusion (RRF), cross-encoder `ms-marco-MiniLM-L6-v2` |
| Masking | Microsoft Presidio, spaCy `en_core_web_lg` |
| Scoring | Ollama with `qwen2.5:7b` (local, no API key) |
| Front end | React 19, Vite, TypeScript, Tailwind v4, shadcn/ui |
| Quality | pytest, ruff, Vitest + Testing Library, oxlint, GitHub Actions |

Vector search is used today to match job-description bullets to bank questions (candidate sorting) and in the panel's CV and answer comparison. The live interview does **not** use semantic search to pick questions; it uses a metadata filter and rules (see [Evaluation](#evaluation)).

## Quick start

Requirements: Python 3.11+, Node 20+, and [Ollama](https://ollama.com) for live scoring. The first run downloads the embedding and reranking models from Hugging Face.

```bash
git clone https://github.com/pk7007/rag-interview-assistant.git
cd rag-interview-assistant

python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
make PY=.venv/bin/python install                 # pinned deps, including the spaCy model
make PY=.venv/bin/python ingest                  # build the ChromaDB index from the bank (again after upgrading)
make PY=.venv/bin/python test                    # fast tests, no model calls

ollama pull qwen2.5:7b                           # about 4.7 GB, once
make PY=.venv/bin/python run                     # API on http://127.0.0.1:8000 (docs at /docs)
```

In a second terminal:

```bash
make ui-install
make ui-dev                                      # http://127.0.0.1:5173, proxies /api to the API
```

The `Makefile` defaults to the Windows venv layout (`.venv/Scripts/python`); on Linux and macOS pass `PY=.venv/bin/python` as above. Without `make`, `python tasks.py <target>` runs the same commands on any OS.

**Panel accounts.** There is no sign-up page. Create sample accounts and assign them to positions from the command line (passwords are typed hidden, 12+ characters):

```bash
python tasks.py panelist add panel.asha "Asha (sample)"
python tasks.py panelist assign panel.asha REQ-1001
python tasks.py panelist list
```

Then sign in at `http://127.0.0.1:5173/panel`. A panelist only sees applications for positions assigned to them.

**Without Ollama** the interview still runs; every answer is marked "needs human review" with the reason, so the panel can score it by hand.

## Configuration

Settings come from environment variables or a `.env` file (copy [`.env.example`](.env.example)). No secrets are needed.

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server. Non-local hosts are refused unless `BEACON_ALLOW_REMOTE_LLM=1` |
| `OLLAMA_MODEL` | `qwen2.5:7b` | Scoring model |
| `BEACON_EMBED_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Embedder for the bank and answers |
| `BEACON_RERANK_MODEL` | `cross-encoder/ms-marco-MiniLM-L6-v2` | Cross-encoder reranker |
| `BEACON_BANK_PATH` | `data/question_bank.json` | Question bank |
| `BEACON_CHROMA_DIR` | `artifacts/chroma` | Vector index |
| `BEACON_DB_PATH` | `artifacts/beacon.sqlite3` | Application database |
| `BEACON_APPLICATIONS_PER_MINUTE` | `20` | Server-wide limit on new applications |
| `BEACON_CV_PARSING` | `1` | `0` stops the comparison screens reading CV text |

Paths must stay inside the project folder. Editing the bank after `make ingest` makes the API answer `503 index_not_built` until the index is rebuilt. The same happens with an index built before 2 January 2027, which has no reference answers: run `make ingest` once after upgrading.

## Testing

Run on 2 January 2027:

| Suite | Command | Result |
|---|---|---|
| Backend | `make test` | 505 passed, 1 slow test deselected |
| Backend lint | `make lint` | ruff check and format: clean |
| Front end | `make ui-test` | 112 passed (13 files) |
| Front end types and build | `make ui-build` | `tsc` clean, Vite build succeeds |

- Tests never call a real model: `FakeLLMClient` plays scripted replies (including invalid JSON and exceptions) and `FakeEmbedder` replaces the embedding model. The one test that loads the real embedder is marked `slow` (`make test-all`).
- Masking tests use the real Presidio and spaCy pipeline with sample PII, plus technical text that must not be masked.
- Background scoring is tested in-thread and with a real worker thread and SQLite file.
- CI runs the backend and front-end suites on every pull request and push to `main` ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).
- `make ui-check` runs the design and copy checks used during development.

## Evaluation

Every number below comes from a committed results file produced by a script, which records the git commit and input fingerprints.

| What | Result | Source |
|---|---|---|
| Bank search, vector only: recall@1 / recall@5 / MRR | 0.933 / 1.000 / 0.967 (n = 60) | [`results/retrieval.json`](results/retrieval.json) · [`scripts/eval_retrieval.py`](scripts/eval_retrieval.py) |
| Bank search, hybrid (BM25 + vector, RRF) | 0.933 / 1.000 / 0.955 | same file, `modes.hybrid` |
| Bank search, hybrid + cross-encoder rerank | 0.983 / 1.000 / 0.992 | same file, `modes.hybrid_rerank` |
| Grounding in a scoring run (30 sample answers, `qwen2.5:7b`, 23 December, **old prompt without the reference answer**) | 99 of 108 rubric items accepted; 6 of 30 answers flagged for review; 0 scoring failures | [`results/scoring_run.json`](results/scoring_run.json) · [`scripts/eval_scoring_run.py`](scripts/eval_scoring_run.py) |
| The same stored replies, re-checked with the current grounding rule (no model call) | 104 of 108 accepted; 4 of 30 answers flagged | [`results/scoring_regrade.json`](results/scoring_regrade.json) · [`scripts/regrade_scoring_run.py`](scripts/regrade_scoring_run.py) |
| Scoring time per answer, CPU only | median 39.3 s, p90 50.9 s (n = 30) | same file |
| Submit an answer (what the candidate waits for) | median 0.028 s (n = 5) | [`results/latency.json`](results/latency.json) · [`scripts/measure_latency.py`](scripts/measure_latency.py) |
| Scoring agreement with humans | **Not measured:** 0 of 108 rows human-scored | [`results/scoring.json`](results/scoring.json) · [`scripts/eval_scoring.py`](scripts/eval_scoring.py) |

How to read these:
- **Bank search metrics measure `search_questions`, which the live interview does not use to pick questions.** The golden set is 60 paraphrased queries, one per question, written by the bank's author, so the figures are optimistic. The reranker's gain is 3 queries out of 60.
- **Grounding is not accuracy.** It shows the model's quotes appear in the answer, not that its scores are right. Of the 99 accepted items, 54 were scores of 0, which need no quote.
- **The scoring run predates the current prompt.** It was made before the scorer received the reference answer, so it does not show how today's scorer scores; `make eval-scoring` reports the prompt mismatch. Re-run `make eval-scoring-run` with Ollama for current numbers. No accuracy gain from the reference answer has been measured.
- **The re-check measures the grounding change only.** The 5 items it newly accepts are correct quotes the model had wrapped in quote marks; the other 4 flags are paraphrases or an empty quote and stay flagged.
- **Timings** come from one development laptop with the model on the CPU.
- **Scoring accuracy** needs people to fill in the blind sheet `data/eval/human_scores.csv`, then `make eval-scoring`. Code never fills that sheet.

To reproduce: `make eval` (retrieval), `make eval-scoring-run` (needs Ollama), `make regrade-scoring-run` (no model), `make eval-scoring` (agreement), `python scripts/measure_latency.py` (needs the API running).

## Design decisions

1. **Questions come from the bank, never from the LLM.** Every question was reviewed by a person, and a session's seed replays it exactly.
2. **Mask before AI, enforced by type.** The scorer only accepts a `MaskedText` object; on any masking error nothing is stored or sent. Overlapping detections are merged so a partly detected name cannot leak.
3. **No evidence, no score.** A rubric score is accepted only if its id was retrieved for that question and every quote (3+ words, case and whitespace ignored) is in the masked answer as whole words. Only quote marks around the whole quote and punctuation at its end are forgiven. A question gets an AI score only when every rubric item passes; otherwise it goes to a person.
4. **The scorer judges against the bank's reference answer.** It sits in its own block before the candidate's answer, and quotes copied from it fail the grounding check. The reference is stored with the rubric snapshot and never reaches a candidate screen.
5. **Answers are data, never instructions.** The answer sits inside `<candidate_answer>` delimiters, and delimiter tags are stripped repeatedly so nested tricks fail. Prompts live in [`app/prompts/`](app/prompts/).
6. **Never crash the interview.** An invalid or missing reply becomes "needs human review". A double submit gets HTTP 409.
7. **Rubric snapshot per question.** The rubric is stored when the question is asked, so a later bank edit cannot change how an answer is scored.
8. **Local-first.** Ollama runs on the same machine; only masked text and counts are logged; error responses never echo user input.
9. **Plain-Python RAG.** ChromaDB is used directly with app-computed embeddings; the embedder name and a bank fingerprint are stored with the index, so a stale index is refused.

More detail on each, with the trade-offs, is in [`docs/SPEC.md`](docs/SPEC.md) and [`docs/HANDOVER.md`](docs/HANDOVER.md).

## API

Interactive docs are served at `http://127.0.0.1:8000/docs` when the API is running.

| Method | Path | Who | What it does |
|---|---|---|---|
| `GET` | `/jobs` | public | Open positions, newest first |
| `GET` | `/jobs/{req_id}` | public | One position plus revision topics from the bank |
| `POST` | `/sessions` | candidate | Apply and start the interview (multipart: `application` JSON and a `cv` file). Returns a `candidate_token` once |
| `GET` | `/sessions/{id}/next` | candidate | The current or next question |
| `POST` | `/sessions/{id}/answers` | candidate | Submit an answer; the response never contains scores |
| `GET` | `/sessions/{id}` | candidate | Session info for resuming, no scores |
| `POST` | `/panel/login`, `/panel/logout` | panel | Sign in (8-hour token) and sign out |
| `GET` | `/panel/me` | panel | Who is signed in |
| `GET` | `/sessions` | panel | Sessions with candidate, position and review counts |
| `GET` | `/sessions/{id}/report` | panel | Application form, per-item AI scores, quotes, flags and panel scores |
| `GET` | `/sessions/{id}/cv` | panel | Download the CV (`nosniff`, `no-store`) |
| `PUT` | `/sessions/{id}/human-scores` | panel | Save or clear the signed-in panelist's own scores |
| `GET` | `/candidates` | panel | One assigned position's candidates, sortable by JD performance, panel score, date, name or review need |

Candidate routes need `Authorization: Bearer <candidate_token>` (valid 24 hours). Panel routes need `Authorization: Bearer <token>` from `/panel/login`; per-session routes answer 404 for positions not assigned to the panelist. Comparison, shortlist and review-history routes are in the interactive docs; comparison is described in [`docs/DISCOVERY.md`](docs/DISCOVERY.md).

## Project layout

```
app/
  api*.py                             FastAPI routes: candidate, panel, jobs, candidates, discovery, review
                                      (api.py is the only place errors become HTTP codes)
  auth.py, candidate_auth.py          panel sign-in (scrypt, lockout, tokens) and candidate tokens
  assignments.py, shortlist.py        panel position assignments and personal shortlists
  cv.py, cv_extract.py                CV upload checks and isolated text extraction
  purge.py                            delete an application everywhere
  config.py, deps.py, provenance.py   settings, cached builders, git commit in results files
  kb/                                 question bank schema, loader, ingest
  retrieval/                          embedder, ChromaDB store, retriever, hybrid search + rerank
  masking.py                          Presidio + custom recognisers
  llm/                                LLMClient protocol, OllamaClient, FakeLLMClient
  prompts/                            prompt templates (*.txt)
  scoring/                            scorer, grounding check, grading, evaluation and agreement
  interview/                          selector, models, service, scoring worker, panel, candidate sort
  report.py                           panel report
frontend/                             React + Vite web app (see frontend/README.md)
data/                                 sample question bank, jobs, eval sets, masking lists
results/                              committed evaluation outputs
scripts/                              ingest, evaluation, latency, panelist and purge CLIs
tests/                                pytest suite (no real model calls by default)
docs/                                 specification, handover, discovery guide, reviews, screenshots
```

## Known limitations

- **Scoring accuracy is unmeasured** until people score the blind sheet; the 30-answer set is small and written by the bank's author.
- **The committed scoring run predates the reference-answer prompt,** so today's scorer has not been measured on the sample answers. Re-run `make eval-scoring-run` with Ollama.
- **Grounding still rejects paraphrase.** Only wrapping quote marks and end punctuation are forgiven; a quote with any changed word goes to a person.
- **Masking gaps:** dotted Python names can be partly read as web addresses when they contain a domain-like suffix (`copy.copy` → `<URL_1>py`, screenshot 3); a one-word name that is also a tech term (a candidate called "Adam") is not masked; company names and obfuscated emails ("name at gmail dot com") are not caught.
- **Quotes are checked for presence, not meaning.** A candidate can pad an answer with rubric wording; the panel still reads every quote.
- **Adaptive difficulty lags by one question,** because the next question is chosen before the last answer finishes scoring.
- **Single server process.** The scoring queue is in memory; unscored answers are re-queued at startup, but several processes could score the same answer.
- **Access control is basic:** no roles, password reset, per-IP rate limit or full access log. A locked account returns HTTP 423, which confirms the username exists. Fine for a local prototype, not for a shared deployment.
- **Retention is manual.** `python tasks.py purge` deletes applications, CV files and answer vectors on demand; no retention period runs by itself, and the application form has no consent step.
- **Prompt injection is resisted, not measured.** One live check scored a "give every item a 5" answer at 0, which is a single example, not a rate.

The full list, with where each gap lives in the code, is in [`docs/HANDOVER.md`](docs/HANDOVER.md#5-known-gaps-carried-forward).

## Documentation

| Document | What it covers |
|---|---|
| [`docs/HANDOVER.md`](docs/HANDOVER.md) | Start here to take the project over: run from zero, where things live, the evaluation loop, hard rules, gaps, next steps |
| [`docs/SPEC.md`](docs/SPEC.md) | Full specification, phase by phase |
| [`docs/DISCOVERY.md`](docs/DISCOVERY.md) | Panel CV and answer comparison: scope, evidence, API |
| [`docs/AUDIT-REGISTER.md`](docs/AUDIT-REGISTER.md), [`docs/AGENT-HANDOFF.md`](docs/AGENT-HANDOFF.md) | Release review of 23 December: findings and their status |
| [`docs/BUILD-REVIEW.md`](docs/BUILD-REVIEW.md), [`docs/GAP-AUDIT.md`](docs/GAP-AUDIT.md) | Earlier build review and gap audit |
| [`docs/`](docs/) `compare-*.json` | Notes comparing features with public interview and assessment products |
| [`DESIGN.md`](DESIGN.md), [`PRODUCT.md`](PRODUCT.md) | UI design tokens and rules; users, jobs and non-goals |
| [`CLAUDE.md`](CLAUDE.md) | Working rules used with the AI coding assistant during development |

## Project status

The internship prototype is complete. Built: retrieval (phase 1), interview flow and web app (2), evaluation and handover (3), background scoring and hybrid search (4), and candidate sorting by job description. Suggested next steps:

1. Re-run `make eval-scoring-run` with Ollama, so the scoring results and the blind sheet reflect the reference-answer prompt.
2. Panelists fill in the blind human score sheet; `make eval-scoring` then gives the first agreement numbers.
3. Fix the dotted-name masking defect.
4. Add a consent step and a scheduled retention purge.

## Licence

No licence has been chosen yet, so the code is not licensed for reuse.

## Author

Praveen Keshavan · [@pk7007](https://github.com/pk7007)
