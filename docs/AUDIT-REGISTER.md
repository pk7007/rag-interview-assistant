# Interview Beacon · issue register

23 December 2026. This register follows the original desktop audit's 54 IDs. Findings overlap. A fix to one row can leave a related risk open. The evidence below reflects source review and recorded tests or artifacts. A test path indicates coverage, not independent production certification.

**Open** means the limitation remains. **Partial** means a narrower case is addressed. **Fixed** applies to the stated defect in the local prototype. **Documented** means an intentional behavior is described accurately. **Measured** means results exist within the scope shown.

## Decisions before expanding use

1. Keep real applicants out until access oversight, masking, deletion and CV handling have been verified. Start with A6, A8–A11, A23–A25 and B7–B8.
2. Obtain independent human judgments and define scoring tolerances before interpreting AI grades. See A1–A5, A7, A18 and B22. Quote checks alone establish no grade accuracy.
3. Keep one local server process. Validate recovery under real database failures and concurrent submissions before increasing concurrency. See A12–A14, A19, A22, B3, B11, B16 and B25.

## A · Existing limitations

| ID | Topic | State | Evidence in this build | Next action or closure check |
| --- | --- | --- | --- | --- |
| A1 | Retrieval test independence | Open | `results/retrieval.json` uses 60 bank queries. | Independently author hard negatives and cross-role queries. |
| A2 | Human scoring agreement | Open | `results/scoring.json` reports zero human scores. | Collect blind ratings and calculate agreement with coverage. |
| A3 | Answer diversity | Open | `results/scoring_run.json` has 108 criteria from only 30 dummy answers. | Expand answer sources and estimate uncertainty by answer. |
| A4 | Reviewer consistency | Open | `app/scoring/sheet.py` has one rating per row. Live panel scores are a separate workflow. | Collect two independent rating sets and measure inter-rater agreement. |
| A5 | Acceptance thresholds | Open | `app/scoring/agreement.py` computes metrics without a release threshold. | Agree on minimum coverage and agreement before examining ratings. |
| A6 | Missed personal details | Open | `app/masking.py` relies on recognizers and allow lists. Ambiguous names and disguised contact details remain a concern. | Evaluate missed personal details and over-masking on labeled dummy answers. |
| A7 | Evidence relevance | Open | `app/scoring/grounding.py` checks literal evidence, not relevance. | Test fluent but incorrect answers and require human inspection. |
| A8 | Account lockout | Open | `app/auth.py` and `app/api.py` expose a distinct account lock response. | Evaluate generic failures, throttling and lockout recovery together. |
| A9 | Panel access and oversight | Partial | P04: `app/assignments.py` limits every panel list, search and per-session route to positions assigned from the command line; others answer 404. `tests/test_assignments.py`. | Add an access history and an assignment audit trail. |
| A10 | Candidate credentials | Fixed | P03: applying returns a token once; only its SHA-256 and a 24-hour expiry are stored. The interview routes need it; a missing, wrong, other-session or expired token answers 404. `tests/test_candidate_token.py`. | The browser keeps it in memory, so a reloaded tab cannot continue the interview. |
| A11 | Application quotas | Partial | P05: `app/search_limit.py` `ApplicationBudget` allows 20 applications per rolling minute per server (`BEACON_APPLICATIONS_PER_MINUTE`), 429 above it. `tests/test_limits.py`. | Add a storage budget; the limit is per process and not per client. |
| A12 | Delayed difficulty updates | Open | `app/interview/service.py` selects using the last completed grade. A backlog can span several turns. | Measure lag and define a deterministic fallback. |
| A13 | Recovery from model outages | Fixed | The panel can retry a fully failed score with a stored rubric and no human marks. Version and concurrency checks run in `tests/test_review_workflow.py`. | Keep partial evidence disputes manual. |
| A14 | Scoring latency | Open | `results/scoring_run.json` (re-run 23 December) shows a 39.27 s median and 50.86 s p90 per answer on this CPU; the earlier run had 29.49 s. One worker queues grades. | Measure queue and inference times under load on the target machine. |
| A15 | Answer search relevance | Measured | `results/answer_search_holdout.json` has 16/19 first-place hits and 7/8 correctly empty searches. | Collect human relevance labels beyond synthetic queries. |
| A16 | Search throttling and latency | Partial | `app/search_limit.py` limits each panelist to 30 searches per minute per instance. Cold startup can still delay search. | Measure first-request and large-index latency. |
| A17 | Search query masking | Fixed | `app/api_panel.py` masks panel queries before retrieval. `tests/test_search_privacy.py` checks failure behavior. | Keep masking regression cases. A6 still applies. |
| A18 | Adversarial answers | Open | `tests/test_scoring.py` covers delimiters and fake model outcomes. | Record paired live-model tests with and without adversarial instructions. |
| A19 | Queue durability | Partial | `app/api.py` recovers outstanding answers at startup. The executor remains process-local. | Add durable job ownership before multi-process deployment. |
| A20 | Retrieval quality and cost | Measured | `results/retrieval.json` shows 56/60 first hits with vectors, 59/60 with reranking. Hybrid alone reduced MRR. | Measure added cost and retest on independent queries. |
| A21 | Browser request deadlines | Fixed | `frontend/src/api/client.test.ts` exercises the AbortController fallback without native timeout support. | Verify the complete app on each supported browser. |
| A22 | Bank version changes | Partial | `app/deps.py` caches the checked store. `scripts/demo_preflight.py` verifies IDs and fingerprint separately. | Rebuild and restart after edits. Bind whole sessions to a version before live bank updates. |
| A23 | Contact data retention | Partial | P07: `scripts/purge.py` deletes a session's rows, CV file and answer vectors by id or age (dry run unless `--yes`). `tests/test_purge.py` checks after reopening the database. | Agree a retention period and schedule it; backups and SQLite free pages are not covered. |
| A24 | CV storage and scanning | Open | `app/cv.py` stores uploaded files. A digest detects changes, not malicious content. | Quarantine and scan uploads, reconcile orphans and remove expired files. |
| A25 | Upload enforcement | Partial | `app/api.py` checks declared length and `app/cv.py` checks size and format markers. | Enforce streaming limits and test large uploads through the intended proxy. |
| A26 | Practice coverage | Partial | `data/question_bank.json` has two topics per role. `PracticeTask.tsx` adds a separate unscored rehearsal. | Expand reviewed topics without giving away active answers. |
| A27 | Legacy sessions without profiles | Fixed | `tests/test_review_workflow.py` covers listing, reporting and answer search without a profile. | Keep the legacy fixture. |

## B · Defects and verification gaps

| ID | Topic | State | Evidence in this build | Next action or closure check |
| --- | --- | --- | --- | --- |
| B1 | Answer persistence | Fixed | `app/interview/service.py` commits the answer, claim and completion together. | Keep rollback and collision tests. |
| B2 | Fallback rubric recovery | Fixed | `app/interview/scoring_worker.py` reconstructs missing rows from a validated snapshot or matching legacy bank entry. `tests/test_background_scoring.py` exercises saving. | A missing or corrupt source still requires manual reconciliation. |
| B3 | Repeated write failure | Partial | `_give_up` in `app/interview/scoring_worker.py` uses a fresh session. A second failed write can leave work pending. | Alert on overdue turns and reconcile them while running. |
| B4 | Partial word matches | Fixed | `app/scoring/grounding.py` uses Unicode word boundaries. `tests/test_scoring.py` covers partial words, adjacent non-ASCII letters and punctuation. | Maintain separate tests for semantic errors under A7. |
| B5 | Stale answer vectors | Fixed | `app/interview/answer_search.py` keys vectors by session, turn and masked content. SQL-eligible IDs bound ranking. | Reclaim outdated vectors under the deletion policy. |
| B6 | Rubric changes | Partial | `app/interview/service.py` snapshots each question's rubric. Tests reject inconsistent item and question IDs. | Legacy rows cannot detect changed criteria under unchanged wording. |
| B7 | Session identifiers in URLs | Partial | The session id is still in paths, but since P03 it no longer opens an interview without the candidate token. | Redact session ids from request logs. |
| B8 | Trusted input policy | Partial | Panel input is masked. `app/kb/ingest.py`, `app/retrieval/evaluation.py` and `app/deps.py` also embed controlled input. | Check all imported records and reconcile the trusted-input policy with `CLAUDE.md`. |
| B9 | Startup order | Fixed | `app/api.py` enqueues warm-up and recovery before accepting requests. `tests/test_startup_order.py` checks order. | Keep the single-worker assumption explicit. |
| B10 | Shutdown behavior | Documented | `docs/HANDOVER.md` describes the non-waiting shutdown in `app/interview/scoring_worker.py`. | Exercise real process termination and recovery. |
| B11 | Worker ownership | Partial | `_finish` checks status and attempt on write. Two workers can still call the model. | Acquire ownership before inference and verify stale failure handlers. |
| B12 | Interrupted final submission | Fixed | The final submission commits atomically. Startup reopens an interrupted legacy session if its answer was never stored. | Preserve the interrupted-session regression test. |
| B13 | Strict score types | Fixed | `app/scoring/scorer.py` uses strict integers. `tests/test_scoring.py` exercises JSON booleans, strings and floats through both attempts. | Preserve validation before grounding. |
| B14 | Rejected score visibility | Fixed | `frontend/src/panel/QuestionAudit.tsx` hides rejected numeric suggestions inside expandable details. | Retain proposed values for authorized review only. |
| B15 | Quote normalization | Documented | `docs/SPEC.md` describes Unicode normalization and word boundaries. Highlight tests cover accents, ligatures and offsets. | Check additional scripts against Python case folding. |
| B16 | Vector search scope | Open | `app/interview/answer_search.py` queries the full vector collection before intersecting eligible rows. | Restrict retrieval to eligible current IDs and measure recall under filters. |
| B17 | Technical search terms | Fixed | `app/retrieval/hybrid.py` preserves C++, C#, F# and .NET tokens. `tests/test_hybrid.py` covers technical terms. | Retain regression tests for versioned names. |
| B18 | Cache protection | Fixed | `app/api_panel.py` sets no-store on both routers and explicit CV responses. | Keep response-header checks when adding endpoints. |
| B19 | Validation privacy | Fixed | `app/api.py` suppresses unknown field names in validation errors, including multipart validation passed by `app/api_candidate.py`. | Test both ordinary and application-form errors. |
| B20 | CV integrity | Fixed | `app/interview/panel.py` verifies file length and SHA-256. `app/api_panel.py` returns the verified bytes. | Retain the same-length file replacement test in `tests/test_api.py`. |
| B21 | Evaluation fingerprints | Fixed | The fingerprint in results/retrieval.json matches the 60 current normalized golden queries. | Recheck when the fixture changes. |
| B22 | Reproducible measurements | Partial | `results/answer_search.json` adds evidence. `results/latency.json` covers asynchronous submissions only. | Capture device provenance, paired HTTP timings and injection results. |
| B23 | Startup test coverage | Fixed | `tests/test_startup_order.py` enters the actual lifespan with a temporary database and a mock worker. | Test process restart with real queue execution separately. |
| B24 | Index reuse tests | Fixed | `tests/test_answer_search.py` records embed calls and checks changed-answer indexing. | Preserve call-count tests under index changes. |
| B25 | Concurrency tests | Partial | File-backed tests cover racing application starts, human edits and retries. Worker failures have separate tests. | Simulate overlapping workers and repeated database write failures. |
| B26 | Test module sizes | Open | `tests/test_api.py`, `test_interview.py`, `test_background_scoring.py` and `test_scoring_eval.py` exceed the approximate 300-line target. | Split by workflow while preserving shared fixtures. |
| B27 | Recovery documentation | Documented | The worker and specification explain that repeated write failures can leave a turn pending. Missing rubric data can prevent manual grading. | Reconcile stuck jobs and missing snapshots operationally. |

## C · Improvement plan and reviewer follow-up (23 December)

Six reviewer passes (security, RAG pipeline, Python, FastAPI, React, TypeScript) read the uncommitted work. None reported a critical or high finding. Rows marked Fixed have a test unless stated.

| ID | Topic | State | Evidence in this build | Next action or closure check |
| --- | --- | --- | --- | --- |
| P02 | Rubric snapshot fallback | Fixed | `app/interview/service.py` `_snapshot` no longer stores a turn without its rubric; an index without the rubric gives 503 `index_not_built`. `tests/test_background_scoring.py::test_question_without_a_readable_rubric_is_not_asked`. | Older rows without a snapshot still use the bank check in `scoring_worker._rubric_for`. |
| P06 | Compare "evidence only" filter | Fixed | Filter removed from `frontend/src/pages/DiscoveryPage.tsx`; every application stays listed with "Review the original application". `DiscoveryPage.test.tsx`. | None. |
| C1 | Skill badges from ordinary words | Fixed | `skills_in` needs exact spelling for Go, REST, React, Rust, Spark, Flask, Git. `tests/test_discovery.py::test_ordinary_words_do_not_earn_skill_badges`. | Badges stay literal mentions, never competence. |
| C2 | Non-ASCII words dropped by search | Fixed | `app/retrieval/hybrid.py` tokenizes with Unicode `\w`. `tests/test_hybrid.py::test_tokenize_keeps_non_ascii_words`. | The December 23 retrieval and answer-search results include the updated tokenizer. Preserve their provenance. |
| C3 | Retry route wiring | Fixed | Moved to `app/api_review.py`: worker injected, attempt number from the database, queue failure is 503 `scoring_unavailable`, unknown session history is 404. `tests/test_review_workflow.py`. | None. |
| C4 | Silent CV extraction failures | Partial | The comparison screen now distinguishes timeouts, disabled parsing and unreadable files. Parser errors log the error type and exit code. | Distinguish a missing parser dependency from an unreadable document. |
| C5 | Shortlist table registration | Fixed | `ShortlistEntry` moved to `app/interview/models.py`, created by every process. | None. |
| C6 | Stale answer vectors | Partial | `VectorStore.delete` exists and the purge removes a session's vectors. Older revisions of a still-stored answer remain until that session is purged. | Prune ids not in the current rows during search sync. |
| C7 | Compare request cost | Open | One `/search/candidates` page extracts and masks up to 10 CVs in the request thread (up to 4 s each, two at a time). | Cache masked CV text per session and CV hash, or lower the page size. |
| C8 | Threshold tuning vs holdout | Open | Discovery (0.35/0.40/0.46) and answer-search (0.30/0.40) cutoffs were tuned on the sets they are reported on; holdout is 8/11 for discovery. `scripts/eval_discovery.py` now records provenance. | Quote holdout numbers only; freeze a holdout baseline before more tuning. |
| C9 | CV passage cap | Fixed | The comparison page warns when the 100-passage or character limit is reached. CV terms can cover more text than the passage search. | Keep the separate eight-page PDF cap in mind. |
| C10 | Front-end robustness | Fixed | Idempotency key works on plain http (`newRequestKey`), highlight regex is guarded for old Safari, position page resets on change, retry button cannot stay stuck, Score-first view no longer mentions AI notes. | Focus handling on Compare paging and live-region announcements remain small a11y items. |

## D · P03–P07 reviewer follow-up (23 December)

Security, FastAPI/Python and React reviewers read `cb574b1..817ea0e` (candidate token, assignments, limits, purge). None reported a critical or high finding.

| ID | Topic | State | Evidence in this build | Next action or closure check |
| --- | --- | --- | --- | --- |
| D1 | Application limit spent by junk requests | Fixed | `start_session` counts an application only after the form, position and CV checks pass. `tests/test_limits.py::test_refused_applications_do_not_use_up_the_limit`. | The limit is still per server process, not per client: add a per-client limit at a reverse proxy. |
| D2 | Purge orphans after a failed file step | Fixed | `--older-than` also sweeps CV files (over an hour old) and answer vectors with no session row (`app/purge.py` `orphan_ids`). `tests/test_purge.py::test_orphan_ids_finds_files_and_vectors_without_a_session`. | None. |
| D3 | Purge racing a submit | Fixed | Purge skips sessions with an answer being scored and, for `--older-than`, interviews the candidate can still continue (active, token not expired). `tests/test_purge.py::test_interview_the_candidate_can_continue_is_skipped_until_its_token_expires`. | `--session` deletes a live interview on purpose; its next request gets 404. |
| D4 | Token response cacheable | Fixed | `POST /sessions` sends `Cache-Control: no-store`. Same test as D1. | None. |
| D5 | Token replaced on replay; 24-hour hard expiry | Partial | A matching retry replaces the previous token within the original 24-hour window. After expiry the request returns 409. | Decide whether to stop rotation after the first interview answer. |
| D6 | Session and token in two commits | Fixed | The token digest and original session now commit together, including for keyless clients. The token test counts commits. | A keyless client can still create duplicates after a lost response. |
| D7 | Interview screen after a refused token | Fixed | A 401/403/404 shows the no-access screen (focused heading, link to positions) instead of "Try again"; `tokenFor` reads own keys only. `InterviewPage.test.tsx`. | Add the no-access screen to the render snapshots. |
| D8 | Purge details | Fixed | The purge command previews deletions by default and now exits with code 1 after partial file or vector deletion. A regression test covers the exit status. | Monitor failure counts and retry incomplete purges. |

## E · Candidate list sorted by JD performance (24 December)

The user chose on 24 December to replace the free-text answer search with a candidate list sortable by the AI's suggested performance on the job description ("Add AI score with guards"). This changes the 11 December decision "show scores, don't rank" and PRODUCT.md principle 2.

| ID | Topic | State | Evidence in this build | Next action or closure check |
| --- | --- | --- | --- | --- |
| E1 | Decision change: AI-suggested sort | Decided | `app/interview/candidate_sort.py` sorts only finished candidates with no pending or flagged matched requirement; flagged answers never count; the rest are listed after with the reason. `frontend/src/pages/PanelCandidatesPage.tsx` shows coverage and a fixed notice, with no rank numbers or score colours. `tests/test_candidate_sort.py`, `PanelCandidatesPage.test.tsx`. | Review with the panel whether the sort changes how people read candidates. |
| E2 | Requirement matching threshold | Open | `app/interview/jd_match.py` uses cosine 0.30, set by reading `results/jd_requirements.json`; some matches are loose. | Label the pairs and choose the threshold on the labels. |
| E3 | Coverage differs between candidates | Documented | Adaptive selection asks different questions, so JD scores can cover different requirements; with 2 topics per role most cover 1–2 of 4. Coverage is shown on every row. | Grow the bank so every requirement is testable. |
| E4 | Unmatched flagged answers | Documented | A flagged answer to a question matching no requirement does not block sorting; the row shows its review count. | Decide whether any flagged answer should list the candidate after. |
| E5 | Answer search route removed | Fixed | `POST /search/answers` removed from `app/api_panel.py`; `tests/test_answer_search.py` checks it is gone. Query masking and the search limit are tested on `POST /search/candidates` in `tests/test_search_privacy.py`. A15, A17, B16 and B24 now concern the evaluation-only module. | None. |
| E6 | Sort ignored coverage (reviewers) | Fixed | A 5.0 on 1 of 4 requirements could sit above a 3.5 on 3 of 4. The sort now groups by requirements scored (most first), then by score in the chosen order; panel score groups by items scored. `test_more_requirements_scored_comes_first_in_either_direction`. | None. |
| E7 | One answer counted for several requirements (reviewer) | Fixed | Each asked question now fills at most one requirement, best similarity first. `test_one_question_counts_for_one_requirement_only`. | None. |
| E8 | Matching and route order (reviewers) | Fixed | Requirement matches are cached per store and position (`test_matches_are_cached_per_store_and_position`). The position check runs before the vector store opens, so a missing index never answers 503 for an unassigned position (`test_an_unassigned_position_is_404_even_when_the_index_is_missing`). Naive SQLite times are read as UTC before comparing. | None. |
| E9 | Screen while loading (reviewer) | Fixed | Another position's rows are never shown; the list is marked busy and shortlist buttons are inactive while loading; paging keeps focus on the status line; the shortlist button keeps one name ("Shortlist" plus the candidate's name) with `aria-pressed`; positions that fail to load offer "Try again". `PanelCandidatesPage.test.tsx`. | None. |
| E10 | No `no-store` on error responses | Open | Error replies from panel routes (401, 404, 422) carry no `Cache-Control: no-store`; this predates the candidate list and applies to every panel route. | Add the header in the exception handlers in `app/api.py`. |

## Verification on 23 December

- Independent review of commit 1532d46 and subsequent working-tree fixes passed 437 backend tests with 94% statement coverage and 102 frontend tests. Python lint and formatting, frontend type checking and production build passed. Eight React Fast Refresh warnings remain.
- The live panel setup check failed. At review time, no active reviewer had an assignment. No permissions were changed. Temporary reviewers were assigned REQ-1003 for isolated browser verification.
- The December 23 agreement report now matches the latest scoring run. It counted 45 accepted items with checked quotes, 54 accepted zero scores without quotes and nine flagged items. No human scores have been recorded.
- Local Chrome exercised a 390-pixel application, private practice, a one-question dummy interview and two desktop reviewers. Both reviewers saved, signed in again, verified persistence and opened the full report and history. Both live Ollama and a simulated unavailable endpoint passed. These checks exercised workflow behavior. The model's numeric output received no expert assessment.
- Additional scope limits include page-only filtering, voluntary score concealment, in-memory application retry keys, history limited to 50 displayed events, and no complete record of access or model versions. Concurrent starts with one key are tested. Reloading creates a fresh draft, so two different keys can still create separate applications.
- The 22 December build review records the earlier research and decision process. This register supersedes its test counts. The original 54 rows track the audit baseline. Additional observations above are outside those counts.

The [application comparison walkthrough](DISCOVERY.md) covers local CV extraction, synthetic retrieval results, comparison and shortlist testing. CV parsing introduces an additional risk under A24. The child process has resource limits but no malware isolation.

### Repeat the checks

From the project root with the documented local environment, run the following commands.

```powershell
.venv/Scripts/python -m pytest -q --cov=app
.venv/Scripts/ruff check app scripts tests tasks.py
.venv/Scripts/ruff format --check app scripts tests tasks.py
npm.cmd --prefix frontend test -- --pool=threads
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
.venv/Scripts/python -m scripts.demo_preflight
.venv/Scripts/python -m scripts.build_audit
.venv/Scripts/python -m scripts.build_market
```

For offline reading place Beacon-audit.html and Beacon-market.html side by side under the names audit.html and comparison.html. Open audit.html. Its local app links need the running frontend and API.
