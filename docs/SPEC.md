# Beacon AI Interview Assistant: Specification

## Goal
An interviewer picks a role (backend, data or ML). Beacon then:
1. Asks questions drawn from a curated question bank.
2. Collects the candidate's answers and masks the PII in them.
3. Scores each answer against retrieved reference material, with citations.
4. Produces a report that a human can audit.

Beacon assists the interviewer. It never makes the hiring decision.

## Phase 1: Knowledge base and retrieval
**Question bank**
- Format: `data/question_bank/<role>/<topic>.yaml`. Each item has these fields:

| Field | Type | Notes |
|---|---|---|
| `id` | str | Unique, `<role>-<topic>-<nnn>` |
| `role` | enum | `backend` / `data` / `ml` |
| `topic` | str | Matches the file name |
| `difficulty` | int | 1 to 3 |
| `question` | str | |
| `reference_answer` | str | |
| `key_points` | list[str] | 2 to 6 items. The scorer grades against these. |
| `tags` | list[str] | |
| `source` | str | `authored` or a citation |

**Chunking.** Each item becomes these chunks:
- `<id>#q`: the question
- `<id>#ref`: the reference answer
- `<id>#kp<n>`: one chunk per key point

Every chunk carries metadata: role, topic, difficulty and qid.

**Index**
- Dense: L2-normalized embeddings, searched by cosine similarity.
- Sparse: BM25 over lowercased word tokens.
- Hybrid: reciprocal rank fusion of the two, with k=60.
- The index is stored in `artifacts/index/`. It is rebuilt when the bank's content hash changes.

**API.** `retrieve(query, role=None, topic=None, difficulty=None, k=5, mode="hybrid") -> list[Hit]`.

**Retrieval eval**
- Golden set: `data/eval/retrieval_golden.yaml`. Each item is a `query` and its `expected_qid`. Queries are paraphrases, not copies of the question text.
- Metrics, at question level, where a hit counts if any of its chunks maps to the expected qid:
  - recall@1
  - recall@5
  - MRR
- The metrics are reported for the dense, BM25 and hybrid modes and written to `results/retrieval.json`.

## Phase 2: Interview flow
- **Masking:** before any LLM call, regexes replace email, phone, URL and handle patterns, and a configurable names list replaces names. The output looks like `[EMAIL_1]`, `[NAME_1]`. The mapping is kept locally and is never sent to the LLM.
- **Generator:** picks the next question by role, target difficulty and topic coverage, preferring topics that haven't been asked yet. It can ask a follow-up when an answer misses key points. Follow-ups are produced by the LLM, conditioned only on the retrieved chunks.
- **Scorer:** a Claude LLM judge that receives the masked answer and the retrieved chunks for the question. It returns JSON with:
  - per key point: a 0 to 5 score, a rationale and `cited_chunk_ids`
  - an overall score
  - a confidence value
- **Grounding check:** each of these flags the score as `ungrounded`:
  - a cited id that is not in the retrieved set
  - a key-point score above 0 with no citation
  - a rationale whose claims don't overlap the cited chunks

  Flagged scores are surfaced and never silently used.
- **Report:** a JSON and Markdown report per session. It contains the questions, the masked answers, the scores with citations, the grounding flags and a summary. A `human_score` field per question is always left empty.
- **API (FastAPI):** `POST /sessions`, `GET /sessions/{id}/next`, `POST /sessions/{id}/answers`, `GET /sessions/{id}/report`.
- **Web front end** (a designed web application, not Streamlit; stack to be confirmed before Phase 2). It talks to the FastAPI backend. Screens:
  - Setup: choose the role and the number of questions.
  - Interview: the current question, an answer box and progress.
  - Report: per-question scores with the cited chunks, grounding flags and a summary.

  It must be responsive and accessible (WCAG AA), and must never display unmasked PII.

## Phase 3: Evaluation and handover
- **Eval set:** `data/eval/scoring_eval.csv` holds a question id, an answer and a `human_score`, with `human_score` left **empty**. People fill it in, never code.
- **Scripts:** `scripts/eval_retrieval.py`, `scripts/eval_scoring.py` and `scripts/eval_grounding.py`. Each writes `results/*.json`. Score-agreement metrics (Spearman, MAE) are computed only over rows where `human_score` has been filled.
- **README:** every number in it is copied from a results file, citing the script and the file.
- **Handover:** `docs/HANDOVER.md` covers architecture, how to run, known limitations and next steps.

## Non-goals
- Hiring decisions
- Multi-tenant auth
- Voice
- Non-English content
