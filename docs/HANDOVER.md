# Handover: Interview Beacon prototype

For the next person working on this repo. The README covers what the project is and why. This page covers how to pick it up: how to run it, where things live, how the evaluation works, and what is still open.

**Status:** prototype, dummy data only, single machine.
- **Phases 1 and 2** (retrieval, interview flow, React app, candidate portal, panel sign-in) are done.
- **Phase 3:** the scoring evaluation pipeline is built and run. Agreement with human scores is **not measured yet**, because no person has filled in the score sheet.
- **Phase 4** includes background scoring and hybrid search. Bank retrieval and answer search have separate benchmarks.
- **2026-12-24:** the panel's "Search answers" page was replaced by a candidate list sorted by JD performance (with guards; see the SPEC section of that name). Run `python -m scripts.demo_preflight` to check the index, built UI, servers and Ollama inventory before presenting.

## 1. Run it from zero

Windows, without `make`, uses `python tasks.py <target>`.

```bash
python -m venv .venv && .venv\Scripts\activate
python tasks.py install          # pinned deps + spaCy model
python tasks.py ingest           # build artifacts/chroma from data/question_bank.json
python tasks.py test             # fast tests, FakeLLMClient, no model calls
# Ollama: install from ollama.com, then
ollama pull qwen2.5:7b
python tasks.py run              # API on 127.0.0.1:8000
python tasks.py ui-install && python tasks.py ui-dev   # web app on 127.0.0.1:5173
python tasks.py panelist add panel.demo "Demo (dummy)" # a panel account
python tasks.py panelist assign panel.demo REQ-1001    # positions it may review
```

A panelist sees only applications for positions assigned to them; with none, the panel lists
nothing. `python tasks.py panelist list` shows each account's positions.

- **Candidate flow:** `/`, then a position, then the form, then prepare, then the interview.
- **Panel:** `/panel`.
- **Without Ollama**, every answer is marked "Needs human review"; see the README section "Ollama (live scoring)".

## 2. Where things live

| Concern | Code | Tests |
|---|---|---|
| Question bank schema and ingest | `app/kb/` | `tests/test_kb.py` |
| Retrieval (`list_questions` for the live selector, `get_rubric`, and `search_questions`, which only the eval uses) | `app/retrieval/` | `tests/test_retrieval.py`, `tests/test_evaluation.py` |
| Masking (Presidio + COLLEGE + Indian IDs) | `app/masking.py`, `data/masking/` | `tests/test_masking.py` |
| LLM client (Ollama, fake) | `app/llm/client.py` | used everywhere |
| Scoring: prompt, validate, retry | `app/scoring/scorer.py`, `app/prompts/` | `tests/test_scoring.py` |
| Grounding check | `app/scoring/grounding.py` | `tests/test_scoring.py` |
| Score + ground, **shared by interview and eval** | `app/scoring/grading.py` | `tests/test_interview.py`, `tests/test_scoring_eval.py` |
| Interview flow and storage | `app/interview/` | `tests/test_interview.py` |
| Background scoring (one worker thread, re-queue at startup) | `app/interview/scoring_worker.py`, lifespan in `app/api.py` | `tests/test_background_scoring.py` |
| Hybrid search: BM25, RRF, cross-encoder rerank | `app/retrieval/hybrid.py` | `tests/test_hybrid.py` |
| Candidate list sorted by JD performance | `app/interview/jd_match.py`, `app/interview/candidate_sort.py`, `GET /candidates`, `scripts/jd_requirements.py` | `tests/test_jd_match.py`, `tests/test_candidate_sort.py` |
| Answer search over masked answers (evaluation only; route removed 2026-12-24) | `app/interview/answer_search.py`, `scripts/eval_answer_search.py` | `tests/test_answer_search.py` |
| Candidate wait times | `scripts/measure_latency.py` (needs `make run`) | writes `results/latency.json` |
| Candidate portal (jobs, form) | `app/jobs.py`, `app/api_jobs.py`, `data/jobs.json` | `tests/test_jobs.py`, `tests/test_api.py` |
| Panel sign-in and scores | `app/auth.py`, `app/api_panel.py`, `app/interview/panel.py` | `tests/test_auth.py`, `tests/test_api.py` |
| Candidate token (interview routes) | `app/candidate_auth.py`, `app/api_candidate.py` | `tests/test_candidate_token.py` |
| Panel position assignments | `app/assignments.py`, `scripts/panelist.py` | `tests/test_assignments.py` |
| Application limit, CV-parsing switch | `app/search_limit.py`, `app/config.py` | `tests/test_limits.py` |
| Purge (delete an application) | `app/purge.py`, `scripts/purge.py` | `tests/test_purge.py` |
| HTTP errors (the only place) | `app/api.py` (`_STATUS`) | `tests/test_api.py` |
| Scoring evaluation | `app/scoring/{evaluation,sheet,agreement}.py`, `scripts/eval_scoring*.py` | `tests/test_scoring_eval.py` |
| Web app | `frontend/src/` (see `DESIGN.md`, `PRODUCT.md`) | `frontend/src/**/*.test.tsx` |

## 3. The evaluation loop

**Retrieval** (`make eval`):
- 60 hand-written paraphrased queries, one per bank question.
- Output: `results/retrieval.json`.

**Scoring** happens in three steps. Only people do step 2.

1. **`make eval-scoring-run`** (needs Ollama):
   - Takes the 30 dummy answers in `data/eval/scoring_answers.json` (10 per role, deliberately mixed strong, partial, weak and off-topic).
   - Puts each through the **same code path as a live interview**: mask, `get_rubric`, then `grade_answer`.
   - Writes `results/scoring_run.json`: per-item AI score, grounding status, evidence and timings.
   - Writes or updates `data/eval/human_scores.csv`.
2. **People fill in `human_score`** in `data/eval/human_scores.csv`:
   - One row per rubric item. Enter a whole number from 0 to 5 and your initials under `scorer`. `notes` is optional.
   - **The sheet is blind.** It has no AI score and no intended quality, so scorers aren't anchored by the AI. Please don't open `results/scoring_run.json` before scoring.
   - Score against the `criterion` only: 0 means not addressed and 5 means fully and correctly addressed.
   - **Saving from Excel:** save as "CSV UTF-8 (comma delimited)".
     - The reader accepts Excel's byte-order mark and its Windows line endings.
     - A semicolon-separated save gives a clear error.
   - **Don't type formulas** (text starting with `=`) into `notes`.
   - **Row order is shuffled with a fixed seed**, so the order gives no hint of an answer's quality.
3. **`make eval-scoring`** (no model needed):
   - Compares the AI's **accepted** scores with the human scores, writes `results/scoring.json` and prints the figures.
   - Measures: exact agreement, agreement within 1 point, mean absolute error, and quadratic-weighted kappa, overall and by role and intended quality.
   - Every human score lands in exactly one bucket:
     - **compared**
     - **AI item flagged**: grounding rejected the AI's score, so there's nothing to compare
     - **answer or criterion changed since scored**: rescore that row
     - **not in the latest run**
   - **With no human scores, it reports no numbers.**
   - **Read every agreement figure with its coverage**, which is compared / (compared + flagged).
     - Flagged items tend to be the weak and off-topic answers, so agreement on accepted items alone describes an easier subset.
     - The output shows coverage overall and for every role and quality group.

Re-running `eval-scoring-run` never overwrites or drops a row someone has scored.
- If an answer's text changes after it was scored, its row is kept, a warning is printed, and the row is reported as changed. It is never silently compared.
- The same applies when a rubric criterion is reworded.
- If the bank or the answer set changes, `eval-scoring` refuses to run until `eval-scoring-run` is rerun.
- If the model can't be reached for any answer, the run writes nothing.

## 4. Hard rules and where they are enforced

| Rule | Enforced by |
|---|---|
| Mask before AI | `score_answer` accepts only `MaskedText`; masking fails closed (`MaskingError`) |
| Grounding | `check_grounding`: the rubric id must be retrieved, and quotes of at least 3 words must appear in the masked answer |
| Retry once, then human review | `score_answer` (`MAX_ATTEMPTS = 2`) |
| Answers are data | `<candidate_answer>` delimiters plus `sanitize_answer` |
| No personal data in logs | Application start stores the original file. Panel discovery masks extracted text before local retrieval. CVs stay outside scoring prompts and logs. |
| AI never decides | no endpoint or screen recommends hire or reject; candidate screens show no scores |
| Honest metrics | `eval_scoring.py` reports nothing for n = 0; `human_score` is never written by code |
| Secrets | `.env` only, never read by tools; `.env.example` is committed |

## 5. Known gaps (carried forward)

- **Scoring accuracy is unmeasured** until people fill in the sheet.
  - `results/scoring_run.json` was made on 23 December with the scoring prompt that had no reference answer. Since 2 January the prompt includes it, so that file (and the blind sheet built from it) describes the old prompt; `make eval-scoring` reports the prompt mismatch. Re-run `make eval-scoring-run` with Ollama before quoting scoring numbers. `results/scoring_regrade.json` (`make regrade-scoring-run`) re-checks the stored replies with today's grounding rule only.
  - The answer set was written by the same author as the bank, so it shares the rubric's vocabulary. Agreement and the grounding-acceptance rate on it will likely be optimistic.
  - It is small: 30 answers, 108 rubric items, clustered by answer. There are no confidence intervals, and the per-role and per-quality figures are anecdotal.
  - There is one human score per row, so there's no human-to-human reference to compare the AI against.
  - No acceptance threshold for scoring quality has been agreed.
- **Recovery after an outage.** Open the full report to retry a failed score when all items are missing, a rubric snapshot exists and no panelist has scored the answer. Partial results require human review. Review history shows the last 50 scoring changes and retry requests. It does not log report views or CV downloads.
- **Scoring runs on the CPU** on the development laptop; see `results/scoring_run.json` for measured times. It runs in one background thread, so the candidate does not wait, but adaptive difficulty lags by one question.
- **The JD-performance sort rests on a provisional match.** Each requirement is matched to bank questions at cosine similarity 0.30, set by reading the matches, not measured. Some matches are loose (for example "Handle concurrency, rate limiting and safe retries" -> the CPython GIL question). Check `results/jd_requirements.json` (`make jd-requirements`) after editing jobs or the bank.
  - With 2 topics per role many requirements are "not tested", so most scores cover 1 or 2 of 4 requirements. Candidates answer different questions, so two scores can cover different requirements. Coverage is always shown and comes first in the order (more requirements scored, then the score); read every score with it.
  - Each answer counts for one requirement only (the one it matches best), so one broad answer cannot fill several.
  - Error replies from panel routes carry no `Cache-Control: no-store` (all panel routes, older than this feature); see AUDIT-REGISTER E10.
  - A flagged answer to a question that matches no requirement does not stop a candidate being sorted; the row still shows "answers to review".
  - The sort runs in Python over one position's sessions on every request (the requirement matches are cached). Fine for a prototype; move it into SQL for hundreds of applications.
- **Answer search has only synthetic labels** and is no longer served (its route was replaced by the candidate list); the module and `python -m scripts.eval_answer_search` (`--holdout`) remain for evaluation. Compare (`POST /search/candidates`) still masks free text and keeps the 30-searches-per-minute limit.
- **Reranker gain is small:** 3 more queries right at rank 1, out of 60. Hybrid without the reranker is slightly worse than vector alone.
- **Applying needs no sign-in.** Valid applications are limited per server process (`BEACON_APPLICATIONS_PER_MINUTE`, default 20), not per client, so a flood of valid-looking applications can still crowd out real ones; put a per-client limit on any reverse proxy.
- **The candidate token lives in browser memory**, so reloading the interview tab ends access from that tab (answers already sent are kept). It expires 24 hours after applying, with no way to extend it. An Idempotency-Key replay issues a fresh token and replaces the old one. The digest and original application commit together. Retries preserve the original deadline and return 409 once it expires.
- **One server process only.** Startup queues model loading and unfinished turns ahead of new work. The in-memory queue drops waiting jobs at shutdown. A running job may finish after the API stops. Multiple processes could duplicate model calls even though the database guards against duplicate results.
- **Contact details are stored as plain text** in SQLite (`candidateprofile`). `python tasks.py purge --session <id>` or `--older-than <days>` (add `--yes`) deletes an application's rows, CV file and answer vectors, but no retention period runs on its own, and purge does not reach backups or SQLite's free pages (run `VACUUM` for that). `--older-than` skips interviews the candidate can still continue and also clears files left by an earlier failed purge. That's acceptable for dummy data only.
- **CVs are stored as plain files** in `artifacts/cvs/` (named by session id), with no virus scan. `BEACON_CV_PARSING=0` stops Compare reading them. Authenticated panel discovery parses verified files on request and retrieves masked excerpts. See [discovery](DISCOVERY.md). Requests over about 2 MB are refused from their Content-Length before the body is read, and a chunked body without a Content-Length gets 411; put a body-size limit on any reverse proxy too. **Treat CVs as untrusted files:** the type check is only on the first bytes, so open them with an up-to-date viewer. A crash between saving a file and the database commit can leave an orphan file in `artifacts/cvs/`.
- **Prep topics are thin:** 2 topics per role, because the bank has only 2 topics per role.
- **Old sessions** created before the candidate form existed (no profile row) are shown to no panelist and have no candidate token; purge is the way to remove them.
- **Access control is basic:** per-position assignments and per-account lockout, but no roles, password reset or comprehensive access log, and no per-IP rate limit.
- **Masking gaps:** a one-word name that is also a tech term ("Adam"), company names, and obfuscated emails.
- **Retrieval metrics are optimistic:** 60 queries, written by the bank's author.

## 6. Suggested next steps

1. **Fill in the score sheet**, then run `make eval-scoring`.
   - The sheet holds one human score per row.
   - Measuring agreement *between people* would need a second, independent copy of the sheet and a small extension to `eval_scoring.py`. That isn't built.
2. **If agreement is low, look at the per-quality breakdown first.**
   - Off-topic answers should score 0. If they don't, tighten `app/prompts/score_system.txt`.
   - Re-run the scoring run and the evaluation after any prompt change, and compare the two `results/scoring.json` files.
3. **Label the JD requirement matches**: have a person mark each pair in `results/jd_requirements.json` as relevant or not, then choose the threshold on those labels instead of by reading.
4. **Agree a retention period** and run `purge --older-than <days> --yes` on a schedule before any real data is ever considered. Real data also needs a privacy review first.
5. **Grow the bank** past 2 topics per role, then extend the retrieval golden set and the answer set to match.
