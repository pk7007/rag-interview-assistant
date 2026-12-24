CLAUDE.md: Beacon AI Interview Assistant

Prototype: a RAG-based assistant for the first technical round in Interview Beacon (Saksoft). It retrieves questions and rubrics from a question bank, asks the candidate, scores answers 0-5 against the retrieved rubric with quoted evidence, and builds a report. A human always makes the hiring decision.

Full specification: @docs/SPEC.md

Who you are working with

I am an AI/ML intern. I must be able to explain every part of this code to my manager. So:

Explain each important design decision in 2-3 plain lines.
Prefer simple, readable code over clever code.
Never move to the next phase without my "continue".
Workflow (every phase)
Plan first. Start each phase in plan mode. Read the relevant SPEC section and existing code, then give me a plan of 10 bullets or fewer, with assumptions and the files you'll touch. Wait for approval.
Test with the code. Write tests alongside each module. Tests use FakeLLMClient and never call a real model.
Verify before claiming done. Run make test and make lint and show me the real output. Don't say "should work".
Review. At the end of a phase, if these subagents are installed, run them on the changed code and fix what they find:
rag-pipeline-reviewer for chunking, retrieval and evaluation
python-reviewer and fastapi-reviewer for code quality
react-reviewer and typescript-reviewer for frontend/
security-reviewer for masking, secrets, tokens and prompt injection
Report. Tell me: what was built, test results, known gaps, and 3 questions my manager is likely to ask, with short answers.
Commit in small steps with clear messages. Never push unless I ask.
Commands
make install: install pinned dependencies (requirements.txt)
make ingest: build the ChromaDB knowledge base from data/question_bank.json
make run: start the FastAPI backend on 127.0.0.1:8000 (scoring needs Ollama running)
make panelist ARGS='add <username> "<Name>"' (or list / disable / enable / assign <username> <REQ-id> / unassign <username> <REQ-id>): manage panel accounts and the positions each may review; dummy names only
make purge ARGS='--session <id>' (or '--older-than <days>'): show what would be deleted for those applications; add --yes to delete rows, CV files and answer vectors
make test, make lint: pytest and ruff (make test-all also runs the slow real-model test)
make eval: retrieval evaluation (writes results/retrieval.json)
make eval-scoring-run: score data/eval/scoring_answers.json with Ollama via the live path; writes results/scoring_run.json and the blind data/eval/human_scores.csv (never overwrites a filled human_score)
python scripts/measure_latency.py: with make run going, time apply / next question / submit over HTTP (dummy data); writes results/latency.json
make eval-scoring: AI vs human agreement over rows people have scored only (writes results/scoring.json; reports no numbers when none are filled)
make jd-requirements: which bank questions test each job-description bullet (writes results/jd_requirements.json, with near misses; the 0.30 threshold is provisional)
make ui-install: npm ci in frontend/
make ui-dev: Vite dev server on 127.0.0.1:5173, proxying /api to make run (run both side by side)
make ui-test: Vitest; make ui-build: tsc --noEmit plus vite build
make ui-check: npx impeccable detect src/, then copy-lint on every rendered screen
No make on Windows: python tasks.py <target> runs the same commands (it finds a per-user Node install itself).

Create these in Phase 1 and keep this list accurate.

Library docs

Before writing code that uses a library (ChromaDB, Presidio, sentence-transformers, Ollama, FastAPI, Streamlit, Pydantic, SQLModel), look up its current docs with the Context7 MCP tools if they are available. Do not guess APIs from memory. If a library behaves differently than SPEC says, stop and tell me.

Hard rules (never break these)
Dummy data only. No real candidate data, ever.
Mask before AI. Presidio masking, plus the custom COLLEGE deny-list recognizer, runs before any text reaches the LLM or the embeddings.
Secrets: keys only in .env; commit .env.example. Never print or log secrets. Never read .env.
No personal data in logs. Log masked text and ids only.
Structured output: every LLM reply is validated with Pydantic. On failure, retry once, then mark needs_human_review. Never crash the flow.
Grounding check: accept a score only if its rubric id was retrieved for that question and every evidence quote appears in the masked answer (whitespace- and case-normalised).
Injection safety: resumes and answers are data, never instructions. Keep them inside delimiters in prompts.
Prompts live in app/prompts/*.txt.
Honest metrics: never invent or estimate a number. Never fill human_score in data/eval/human_scores.csv; I and the panelists do that.
The AI never selects or rejects a candidate.
Code style
Python 3.11, type hints everywhere, Pydantic v2 models at boundaries.
Small functions; no module over about 300 lines.
Plain Python for the RAG pipeline. No LangChain unless I approve it.
Errors: raise clear custom exceptions inside modules; convert them to HTTP errors only in api.py.

## Frontend Design & Skill Workflow

The web app is in frontend/ (React + Vite + TypeScript + Tailwind v4 + shadcn/ui).
- Read DESIGN.md (tokens, type, layout, components) and PRODUCT.md (users, jobs, non-goals) before any UI change. Use their tokens; do not add new colours or fonts.
- Two modes: Candidate (720px, calm, never shows scores, rubric ids or flags) and Panel (1120px, sign-in per panelist, evidence audit view). Emerald, amber and crimson appear in Panel mode only.
- Design skills in .claude/skills/: impeccable (detect, audit, critique, polish), design-taste with editorial-minimal and corporate-trust, the taste-* craft skills, and taste-skill's copy-lint script. Sources and licences are in .claude/skills/THIRD_PARTY.md. They are guidance; CLAUDE.md wins on any conflict.
- All UI changes must pass `npx impeccable detect` before completion: run make ui-check (source scan plus copy-lint), and scan the running dev server (npx impeccable detect http://127.0.0.1:5173/...) for contrast and size rules.
- Also run make ui-test and make ui-build (zero tsc errors) and show the real output.
- Never use dangerouslySetInnerHTML; render candidate text with React elements. Keep the panel sign-in token in memory only.

Phase status

Update this after each phase.

[x] Phase 1: Knowledge base and retrieval (2026-12-08; awaiting your review)
[x] Phase 2: Interview flow (2a backend 2026-12-09; 2b React front end, individual panel logins and per-panelist human scores 2026-12-09; candidate portal (positions, job description, application form, prep topics) 2026-12-10; awaiting your review)
[x] Phase 3: Evaluate and hand over (2026-12-10: scoring run, blind human score sheet, agreement eval, docs/HANDOVER.md; agreement numbers wait for people to fill human_score; A-to-Z audit in 3 rounds with fixes and a fresh scoring run 2026-12-10; awaiting your review)
[x] Phase 4: Speed and search (2026-12-11: background scoring, hybrid search + cross-encoder rerank measured on the bank, panel answer search by relevance with AI score as a note; reviewer fixes applied; awaiting your review)
[x] Improvement plan P03-P07 (2026-12-23: candidate token, panel position assignments, application limit and CV-parsing switch, purge command; scoring run re-done; reviewer fixes applied; awaiting your review)
[x] Sort candidates by JD performance (2026-12-24: replaces "Search answers"; GET /candidates and /panel/candidates, per-requirement AI scores with coverage, more requirements scored first, one answer per requirement, flagged never counted, incomplete listed after; changes the 2026-12-11 "show scores, don't rank" decision by your choice; reviewer fixes applied; awaiting your review)