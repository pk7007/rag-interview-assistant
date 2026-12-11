# Interview Beacon prototype: Specification

> **Status:** draft written in this repo to match the kit's CLAUDE.md, because the kit's own SPEC.md was not available. If the kit SPEC turns up, reconcile the two and update this file.

## Goal
Assist the **first technical interview round**:
1. Pick questions from a question bank, matched to the role and difficulty.
2. Collect the candidate's answers, with PII masked before any AI step.
3. Score each answer 0–5 against the retrieved rubric, quoting evidence from the answer.
4. Produce a report for a human panel.

The AI never selects or rejects a candidate. **Dummy data only.**

## Phase 1: Knowledge base and retrieval (built)

**Question bank: `data/question_bank.json`**
- The top level is `{version, note, questions[]}`.
- Each question has these fields:

| Field | Rule |
|---|---|
| `id` | `<role>-<topic>-<nnn>`, unique |
| `role` | `backend` / `data` / `ml` |
| `topic` | lowercase, `[a-z0-9_]` |
| `difficulty` | 1 to 3 |
| `question` | |
| `reference_answer` | |
| `rubric` | 2 to 6 items, each `{id, criterion}` |
| `tags` | |
| `source` | |

- Rubric ids must be `<qid>-r1`, `<qid>-r2`, … in order. The Phase 2 grounding check uses these ids.
- The bank is validated by Pydantic (`app/kb/schema.py`). An invalid bank fails `make ingest` and `make test`.

**Store: ChromaDB `PersistentClient` at `artifacts/chroma/`**
- One collection, `question_bank`, with cosine distance and telemetry off. It holds two kinds of record:

| `kind` | Record id | Embedded text | Used for |
|---|---|---|---|
| `question` | question id | question + reference answer | picking the next question |
| `rubric` | rubric id | rubric criterion | fetching the rubric for scoring |

- Every record carries the metadata `qid`, `role`, `topic`, `difficulty` and `kind`.
- Embeddings come from sentence-transformers `all-MiniLM-L6-v2`, computed by the app rather than by Chroma. The embedder name is stored on the collection, and a mismatch raises `EmbedderMismatchError`.
- `make ingest` drops and rebuilds the collection, so repeated runs are idempotent and questions removed from the bank disappear from the store.

**API (`app/retrieval/retriever.py`)**
- `search_questions(store, query, role, difficulty, exclude_ids, k)` returns `QuestionHit` results, best first.
- `get_rubric(store, qid)` returns `RetrievedRubricItem` results in rubric order. It raises `UnknownQuestionError` if the question has no rubric.

**Retrieval evaluation (`make eval`)**
- The golden set is `data/eval/retrieval_golden.json`: one paraphrased query per question, written by hand.
- Metrics are at question level over the whole bank, with no role filter: recall@1, recall@5 and MRR, ranked to depth 10.
- Output goes to `results/retrieval.json`, which records the script, git commit, the bank and golden-set hashes, and the embedder.

## Phase 2: Interview flow (built)
- **Masking:** Presidio, plus a custom `COLLEGE` deny-list recognizer, runs before any text reaches the LLM or the embeddings. Logs contain only masked text and ids.
- **Generator** (`app/interview/selector.py`): chooses the next question **by rule**, not by semantic search. It calls `list_questions` (a metadata filter: role, difficulty, `exclude_ids` = the questions already asked), prefers an uncovered topic and the nearest difficulty, then picks at random with a per-session seed. `search_questions` is the bank's semantic search; it is what `make eval` measures, and it is not used in the live flow.
- **Scorer:** an LLM scores each rubric item 0–5 and returns `rubric_id` plus `evidence_quotes`.
  - The reply is validated with Pydantic. On failure it retries once, then marks the item `needs_human_review`.
  - Prompts live in `app/prompts/*.txt`. Answers and resumes stay inside delimiters as data, never as instructions.
  - Tests use `FakeLLMClient`.
  - LLM provider: **to confirm in the Phase 2 plan** (CLAUDE.md lists Ollama).
- **Grounding check:** a score is accepted only if both hold:
  - its `rubric_id` came from `get_rubric` for that question
  - every evidence quote appears in the masked answer, after whitespace and case normalisation
- **Report:** per-question scores, evidence and flags, for human review.
- **API:** FastAPI (`app/api.py`), which converts module exceptions into HTTP errors. Sessions are persisted with SQLModel.
- **Panel access:** individual panelist accounts (created from the command line, scrypt passwords, 5-failure lockout, 8-hour sign-in tokens stored as SHA-256). Each panelist enters their own 0–5 score per rubric item; others' scores are visible read-only.
- **Front end:** a designed **React + Vite** web app with candidate and panel screens. This replaces the Streamlit pages CLAUDE.md lists, by the user's decision on 2026-12-08.
- **Candidate portal** (added 2026-12-10 at the user's request, modelled on a careers-site flow):
  - The steps are: open positions → position details → application form → prepare → interview.
  - Positions are dummy postings in `data/jobs.json`, validated by `app/jobs.py`. Each one maps to a bank role and a question count. A position past its `apply_before` date is not listed, and applying to it returns 409.
  - The form collects name, email, phone, experience and a message. It is stored in `CandidateProfile` for the panel only and never reaches the masker, the LLM, the embeddings or the logs.
  - **CV upload** (added 2026-12-10): required, PDF or Word (.docx), up to 2 MB (`app/cv.py`). The type is decided by the file's content (`%PDF-`, or a zip holding `word/document.xml`) and must match the extension; otherwise 415, and over 2 MB 413. Nothing is stored when the CV is refused. The file is saved as `artifacts/cvs/<session_id>.<pdf|docx>` with a `CandidateCV` row (cleaned display name, size, SHA-256). It is never parsed and never reaches the masker, the LLM, the embeddings or the logs. Panelists download it from `GET /sessions/{id}/cv` (sign-in required, sent as a `nosniff` attachment).
  - Prepare lists the bank's topics and their most common tags for the role. No AI is used.

## Phase 3: Evaluate and hand over (built; human scores pending)
- **Answer set:** `data/eval/scoring_answers.json` holds 30 dummy answers, 10 per role.
  - Their intended quality is mixed: strong, partial, weak and off-topic.
  - The file is validated by `app/scoring/evaluation.py`, and every `qid` must be in the bank.
- **Scoring run** (`make eval-scoring-run`, needs Ollama):
  - Each answer goes through the live path: mask, `get_rubric`, then `grade_answer` (`app/scoring/grading.py`, shared with the interview).
  - It writes `results/scoring_run.json`, with per-item AI scores, grounding statuses and measured timings.
- **Human scores:** `data/eval/human_scores.csv` has an empty `human_score` column. Only people fill it in.
  - The sheet is **blind**: it holds no AI score and no intended quality.
  - Re-running never overwrites or drops a scored row (`app/scoring/sheet.py`).
- **Scoring eval** (`make eval-scoring`):
  - Agreement is computed only over rows a human has filled in, compared with the AI's **accepted** scores (`app/scoring/agreement.py`).
  - It measures exact agreement, agreement within 1 point, MAE and quadratic-weighted kappa, overall and by role and intended quality.
  - Flagged, stale and unmatched rows are counted, not compared.
  - With n = 0 it reports no numbers. Output: `results/scoring.json`.
- **README:** every number cites a `results/*.json` file and the script that produced it.
- **Handover:** [`docs/HANDOVER.md`](HANDOVER.md).

## Phase 4: Speed and search (built 2026-12-11)
- **Background scoring** (`app/interview/scoring_worker.py`):
  - Submit masks the answer (fail closed), stores the **masked** text, sets the turn to `SCORING`, queues it and returns. The next question is served at once; a `SCORING` turn counts as answered.
  - One worker thread (`ThreadPoolExecutor(max_workers=1)`) runs `get_rubric` and `grade_answer`, exactly as before. Each job opens its own database session.
  - Any error, including one while storing the result or a failed enqueue, ends as `needs_human_review` with a reason. Turns still `SCORING` at startup are queued again, after the models are loaded.
  - Adaptive difficulty uses the latest **finished** score, so it lags by one question (decided 2026-12-11).
  - The panel report marks a question `scoring` and counts them; the web report refreshes itself while any remain.
- **Hybrid search** (`app/retrieval/hybrid.py`, plain Python):
  - BM25 (k1 1.5, b 0.75) and the vector ranking are fused by Reciprocal Rank Fusion (k = 60), then the top 20 are re-ordered by the cross-encoder `cross-encoder/ms-marco-MiniLM-L6-v2` (`BEACON_RERANK_MODEL`). Tests use `FakeReranker`.
  - `search_questions(..., mode="vector" | "hybrid" | "hybrid_rerank")`; vector stays the default. `make eval` reports all three modes in `results/retrieval.json` (`modes`). The live selector stays rule-based.
- **Panel answer search** (`app/interview/answer_search.py`, `POST /search/answers`, sign-in required):
  - A second Chroma collection, `answers`, holds embeddings of **masked** answers only (ids `turn-<id>`), filled lazily at search time. Names from the form and CVs are never embedded.
  - The body is `{q (1-200 chars, not blank), role?, req_id?, needs_review?}`; a POST keeps the query out of access logs. Responses are `no-store`.
  - Results are ordered by relevance, never by AI score (PRODUCT.md principle 2, decided 2026-12-11). An answer is listed only if the reranker logit is above 0 or it contains at least half the search words. Up to 50 results.
  - Its quality is **not measured** (no golden set).
- **Latency:** `scripts/measure_latency.py` times apply, next question and submit over HTTP and writes `results/latency.json`.
