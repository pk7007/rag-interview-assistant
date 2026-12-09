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
security-reviewer for masking, secrets, tokens and prompt injection
Report. Tell me: what was built, test results, known gaps, and 3 questions my manager is likely to ask, with short answers.
Commit in small steps with clear messages. Never push unless I ask.
Commands
make install: install pinned dependencies (requirements.txt)
make ingest: build the ChromaDB knowledge base from data/question_bank.json
make run: start the FastAPI backend on 127.0.0.1:8000 (the React UI arrives in Phase 2b; scoring needs Ollama running)
make test, make lint: pytest and ruff (make test-all also runs the slow real-model test)
make eval: retrieval evaluation now (writes results/retrieval.json); scoring eval from Phase 3
No make on Windows: python tasks.py <target> runs the same commands.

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
Phase status

Update this after each phase.

[x] Phase 1: Knowledge base and retrieval (2026-12-08; awaiting your review)
[~] Phase 2: Interview flow (2a backend done 2026-12-09, awaiting your review; 2b React front end not started)
[ ] Phase 3: Evaluate and hand over