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
  - Since 2027-01-02 the scorer also gets the bank's **reference answer**, in its own `<reference_answer>` block before the candidate's answer, so it judges against a model answer instead of guessing what good looks like. The prompt says evidence quotes come only from the candidate's answer; the grounding check enforces it.
  - Where it comes from: `make ingest` keeps each question's reference answer in the question record's metadata, `get_rubric` returns it on the `RetrievedRubric`, and the rubric snapshot stored when a question is asked carries it. Search results and candidate routes never return it.
  - An index built by an earlier ingest has no reference answers: `get_rubric` raises `IndexNotBuiltError`, so no new question is asked (the API answers 503 `index_not_built`) until `make ingest` is run again.
  - A turn asked before the change has a snapshot without a reference. The worker scores it from the rubric alone, and the prompt says no reference is available. It never takes today's reference from the bank, because the bank may have been edited since the question was asked.
  - The reply is validated with Pydantic. On failure it retries once, then marks the item `needs_human_review`.
  - Prompts live in `app/prompts/*.txt`. Answers and resumes stay inside delimiters as data, never as instructions.
  - Tests use `FakeLLMClient`.
  - LLM provider: **to confirm in the Phase 2 plan** (CLAUDE.md lists Ollama).
- **Grounding check:** a score is accepted only if both hold:
  - its `rubric_id` came from `get_rubric` for that question
  - every evidence quote appears in the masked answer, after NFKC normalization, format character removal, straightening curly quotes, mapping en and em dashes to hyphens, collapsing whitespace and case folding. Quotes require three or more words and Unicode word boundaries at the outer edges. If a quote is not found as given, it gets one second chance with matching quote marks (`"`, `'`, backtick, or curly quotes) around the whole quote and punctuation at its end (`. , ; : ! ?` and an ellipsis) removed; marks are stripped only when they wrap the whole quote (`"a" and "b"` keeps its marks), the stripped quote must start after a space, bracket or quote mark and end at a space, the end of the answer, or punctuation followed by one (so `is 2.` never matches `is 2.5` and `production.` never matches `production-grade`); every other character must still match, and three words must remain (since 2027-01-02). The browser maps matches back to original text offsets. JavaScript approximates Python case folding.
- **Report:** per-question scores, evidence and flags, for human review.
- **API:** FastAPI (`app/api.py`), which converts module exceptions into HTTP errors. Sessions are persisted with SQLModel.
- **Panel access:** individual panelist accounts (created from the command line, scrypt passwords, 5-failure lockout, 8-hour sign-in tokens stored as SHA-256). Each panelist enters their own 0–5 score per rubric item; others' scores are visible read-only. Since 2026-12-23 a panelist sees only applications for positions assigned to them; see "Access, limits and deletion" below.
- **Front end:** a designed **React + Vite** web app with candidate and panel screens. This replaces the Streamlit pages CLAUDE.md lists, by the user's decision on 2026-12-08.
- **Candidate portal** (added 2026-12-10 at the user's request, modelled on a careers-site flow):
  - The steps are: open positions → position details → application form → prepare → interview.
  - Positions are dummy postings in `data/jobs.json`, validated by `app/jobs.py`. Each one maps to a bank role and a question count. A position past its `apply_before` date is not listed, and applying to it returns 409.
  - The form collects name, email, phone, experience and a message. It is stored in `CandidateProfile` for the panel only and never reaches the masker, the LLM, the embeddings or the logs.
  - **CV upload** (added 2026-12-10): required, PDF or Word (.docx), up to 2 MB (`app/cv.py`). The type is decided by the file's content (`%PDF-`, or a zip holding `word/document.xml`) and must match the extension; otherwise 415, and over 2 MB 413. Nothing is stored when the CV is refused. The file is saved as `artifacts/cvs/<session_id>.<pdf|docx>` with a `CandidateCV` row (cleaned display name, size, SHA-256). Panel discovery can parse verified bytes on demand. Only masked excerpts reach the local retrieval models. The CV stays outside scoring prompts and logs. Panelists download it from `GET /sessions/{id}/cv` (sign-in required, sent as a `nosniff` attachment).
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
  - The worker flags scoring and enqueue failures for human review. If the database also rejects the recovery write, a turn may remain `SCORING`. Before serving requests, the app queues model warm-up followed by pending turns in submission order. The worker processes these before new submissions.
  - Adaptive difficulty uses the latest **finished** score, so it lags by one question (decided 2026-12-11).
  - The panel report marks a question `scoring` and counts them; the web report refreshes itself while any remain.
- **Hybrid search** (`app/retrieval/hybrid.py`, plain Python):
  - BM25 (k1 1.5, b 0.75) and the vector ranking are fused by Reciprocal Rank Fusion (k = 60), then the top 20 are re-ordered by the cross-encoder `cross-encoder/ms-marco-MiniLM-L6-v2` (`BEACON_RERANK_MODEL`). Tests use `FakeReranker`.
  - `search_questions(..., mode="vector" | "hybrid" | "hybrid_rerank")`; vector stays the default. `make eval` reports all three modes in `results/retrieval.json` (`modes`). The live selector stays rule-based.
- **Panel answer search** (`app/interview/answer_search.py`; its route `POST /search/answers` was removed on 2026-12-24 and replaced by the candidate list below; the module stays for `scripts/eval_answer_search.py`). As built on 2026-12-11:
  - The `answers` Chroma collection indexes masked answers lazily. Keys include session ID, turn ID and a fingerprint of the masked text. Ranking considers only keys matching the current filtered database rows. This answer index excludes application fields and CVs. The [discovery workflow](DISCOVERY.md) uses request-local vectors for masked passages.
  - The API masks queries before retrieval and removes placeholders. A query with no remaining letters or digits yields no results. Masking failures return 503. Each panelist can perform 30 searches per rolling minute per app instance before receiving 429.
  - The body is `{q (1-200 chars, not blank), role?, req_id?, needs_review?}`; a POST keeps the query out of access logs. Responses are `no-store`.
  - Up to 50 results are ordered by relevance, never by AI score. A positive reranker logit or at least half the distinct query words can qualify a result. For two terms, a one-word match needs cosine similarity of at least 0.30 to pass the keyword rule. If nothing qualifies for a multi-term query, the closest answer can be shown at similarity 0.40 or above.
  - These provisional thresholds use the default MiniLM models. See `results/answer_search.json` for tuning and `results/answer_search_holdout.json` for separate synthetic validation.

## Candidate rehearsal and panel review

The optional preparation exercise uses a fictional communication task. The browser keeps the draft only while the page is mounted. The assessed interview requests a browser warning before closing or reloading with an unsent answer.

The panel can open **Score first** from the sessions list. This view hides applicant details, AI scores and evidence, review flags and peer scores. The reviewer sees the masked answer, criteria and their own saved scores. **Reveal full report** switches back. This is voluntary presentation behavior. The underlying authorized report still contains all fields and the session list shows review counts.
- **Latency:** `scripts/measure_latency.py` times apply, next question and submit over HTTP and writes `results/latency.json`.

## Application recovery and review controls

- A draft sends an optional UUIDv4 Idempotency-Key to POST /sessions. SQLite reserves a digest before CV storage. A replay with the same validated application, position, CV filename and file hash returns the original session. Changed content under that key returns 409. Reloading discards the draft and key. New keys can start new sessions.
- The panel displays 25 sessions per page. The review filter applies to the current page. Score first hides model and peer marks until reveal. This voluntary view does not enforce independent ratings.
- GET /sessions/{session_id}/review-history returns the latest 50 recorded edits, clears and retry requests to authenticated panelists. Events begin when this build is installed. They are ordinary database rows without tamper protection.
- POST /sessions/{session_id}/turns/{position}/retry accepts the current version from the report. Only fully failed attempts with stored masked answers, available rubrics and no current human marks qualify. Stale attempts cannot replace newer work. A retry leaves interview difficulty unchanged. Missing rubric data can prevent manual grading. Repeated database failures can require operator intervention.

## Access, limits and deletion (built 2026-12-23)

- **Candidate token** (`app/candidate_auth.py`): `POST /sessions` returns `candidate_token` once (`Cache-Control: no-store`). `GET /sessions/{id}`, `/next` and `/answers` need it as `Authorization: Bearer`; a missing, wrong or expired token answers 404, the same as an unknown session. Only its SHA-256 is stored, with an expiry 24 hours after issue. The browser keeps it in memory, so a reload ends access from that tab. An Idempotency-Key replay issues a fresh token that replaces the old one within the original 24-hour window. Expired replays return 409. The session and digest are created in a single transaction.
- **Panel assignments** (`app/assignments.py`, table `panelassignment`): every per-session panel route (report, CV, human scores, review history, retry, shortlist) answers 404 for a position not assigned to the panelist; lists, the candidate list, shortlist and discovery are filtered the same way. Sessions without an application form are shown to no panelist.
- **Application limit** (`BEACON_APPLICATIONS_PER_MINUTE`, default 20): applications that pass the form, position and CV checks count in a rolling minute per server process; above it, 429 `application_limit` and nothing is stored.
- **CV parsing switch** (`BEACON_CV_PARSING`, default on): off, Compare skips CV extraction and reports CV search as disabled. Timeouts and character or passage limits are displayed separately.
- **Purge** (`app/purge.py`, `python tasks.py purge`): `--session <id>` or `--older-than <days>`, a dry run unless `--yes`. Deletes the session's rows in one transaction, then its CV file and answer vectors; prints counts only. Skips sessions with an answer being scored; `--older-than` also skips interviews the candidate can still continue and sweeps CV files (over an hour old) and vectors whose session row is gone.

## Candidate list sorted by JD performance (built 2026-12-24)

Replaces the free-text answer search, by the user's decision on 2026-12-24 ("Add AI score with guards"). This changes the 2026-12-11 decision "show scores, don't rank" and PRODUCT.md principle 2. The AI still never selects or rejects.

- **Requirements** (`app/interview/jd_match.py`): each bullet of a position's `description` is one requirement. It is matched against the bank questions of the position's role using the stored question vectors (question + reference answer, MiniLM). A question counts when cosine similarity is at least `JD_MATCH_THRESHOLD` = 0.30. The threshold is **provisional**: it was set by reading the matches, not measured against labels. `make jd-requirements` writes every match and the closest near misses to `results/jd_requirements.json`. The matches are cached per vector store and position, so a rebuilt index is matched again.
- **Per candidate** (`app/interview/candidate_sort.py`): each asked question is given to at most one requirement. Pairs are taken best similarity first, so a broad answer counts once, for the requirement it matches best. The chosen question supplies its accepted AI question score (0–5); the best available match decides even when it is flagged or still scoring. A requirement is `scored`, `pending` (still scoring), `flagged` (needs human review or no score; **never counted**) or `not_tested`. JD performance is the mean over scored requirements, always shown with coverage ("1 of 4 requirements scored").
- **Guard:** only candidates whose interview is finished, with no pending or flagged *matched* requirement and at least one scored, are sorted by JD performance. Inside that group, more requirements scored always comes first; the chosen order (highest or lowest first) applies to the score within the same coverage, so a 5.0 on 1 of 4 requirements never sits above a 3.5 on 3 of 4. Everyone else is listed after, newest first, with the reason. A flagged answer to a question that matches no requirement does not block sorting; the row still shows its review count. The panel-score sort (mean of every panelist's 0–5 scores) groups by the number of rubric items people scored first and lists candidates without panel scores after in the same way. Other sorts: date applied, name, answers needing review. Ties: newest application first, then session id.
- **Route** `GET /candidates?req_id=&sort=&direction=&page=&needs_review=` (`app/api_candidates.py`): sign-in required, `no-store`, 25 per page (pages 1–1000); an unassigned or unknown `req_id` answers 404, checked before the vector store is opened, so a missing index (503) never reveals a position. It takes no free text, so no masking or search limit applies.
- **Screen** `/panel/candidates` (`/panel/search` redirects): position, sort, order and "answers to review" controls; the requirements; per row JD performance with coverage, panel average, review badges, the panelist's own shortlist toggle, the report link and a per-requirement breakdown with the matched question. A fixed notice says the sort uses AI-suggested scores, more requirements scored comes first, flagged answers are not counted, incomplete candidates are listed after and the panel decides. Every row looks the same: no rank numbers or score colours.
- **Limits:** the bank has 2 topics per role, so many requirements are `not_tested`. Candidates for one position answer different questions (adaptive selection), so their scores can cover different requirements. The sort runs in Python over one position's sessions, which suits prototype scale.
