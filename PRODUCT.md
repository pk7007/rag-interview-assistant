# Product

## Platform
web

## Stack
- **Front end:** React + Vite + TypeScript, Tailwind CSS, shadcn/ui (`frontend/`).
- **Back end:** FastAPI (`app/api.py`), SQLite via SQLModel, ChromaDB, Presidio, Ollama. It runs locally.

## Users
1. **The candidate** picks an open position, reads its description, fills in a short application form, sees topics to revise, and then takes the first technical round in the browser.
   - Usually a fresher or early-career engineer.
   - They may be nervous, and the round is timed by the panel, not by the app.
   - They need a calm screen: one question at a time and a clear way to submit.
2. **The panel** (interviewers and HR) reviews the round afterwards.
   - They need to audit every AI suggestion quickly: the score, the quoted evidence, and why an item was flagged.
   - They record their own score for each rubric item.

## Product Purpose
The app helps a human panel run and review the first technical interview round consistently.
- Questions come from a vetted bank.
- Answers are masked for personal data before any AI step.
- AI scores are suggestions, and each one must be backed by quotes from the answer.

## Positioning
This is an internal, document-grade evaluation tool, not an "AI hiring" product. Trust comes from showing the evidence, never from hiding it.

## Operating Context
- It's a single-user local prototype on 127.0.0.1, with dummy data only.
- The candidate and the panel use the same machine or browser at different times.
- Panel screens need an individual panelist sign-in; each panelist's scores are their own.

## Capabilities and Constraints
- The candidate never sees a score, a rubric, or a hint.
- The panel sees the masked answer, never the raw one. The raw answer is never stored.
- `human_score` is entered only by people. The app never fills it in.
- When AI scoring fails (for example, Ollama is not running), the answer is still saved and flagged for human review.

## Brand Commitments
- "AI notes are evidence-grounded suggestions. Human panel decides." This line appears on every panel screen.
- No hype language: never "AI-powered hiring", "smart", or "revolutionary".

## Evidence on Hand
- Retrieval evaluation: `results/retrieval.json` (recall@5 = 1.000, n = 60, on a small, author-written golden set). MRR: vector 0.967, hybrid 0.955, hybrid + rerank 0.992.
- Candidate wait on submit: `results/latency.json` (median 0.028 s, n = 5; scoring runs in the background).
- Scoring agreement with humans: not measured yet (Phase 3).

## Product Principles
1. **Evidence before verdict.** Every AI score sits next to the exact quote that supports it.
2. **The human decides.** The UI never selects or rejects candidates. Since 2026-12-24 the panel may sort one position's candidates by the AI's suggested performance on the job description, but only with its guards: coverage is shown next to every score and comes first in the order, flagged answers are never counted, incomplete candidates are listed after (never hidden), and there are no rank numbers, "top" badges or score colours.
3. **Calm for the candidate, dense for the panel.**
4. **Privacy by default.** Show placeholders such as `<PERSON_1>`, never personal data.

## Accessibility & Inclusion
- Target WCAG 2.2 AA.
- Everything works with the keyboard alone, with visible focus rings.
- Status is never shown by colour alone: each badge carries a text label.
- Motion respects `prefers-reduced-motion`.
- Plain, non-idiomatic English, because many candidates are not native speakers.
