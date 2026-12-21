# Beacon gap audit · 21 December 2026

Baseline `ab981e7`. Scope includes the interview flow, evaluation, panel UI, test suite and documented deployment assumptions. Use dummy applications for the local demo. The evidence does not support live hiring use.

## Findings and decisions

| Area | Evidence and impact | Action |
| --- | --- | --- |
| Manual review | Worker and queue errors previously saved an empty array. The panel accepts only stored rubric IDs, leaving reviewers unable to score. Ordinary invalid model replies already retained criteria. | Rebuild missing rows on exceptional paths using the bank, matching both question ID and wording. Test actual panel saves and mismatches. This avoids an extra store read on every successful submission. It cannot detect rubric-only changes or repair old rows. |
| Report refresh | A failed request left the previous report object unchanged. The timer depended on a changed object. | Schedule the next request after completion, retry network and server failures three times, then offer manual reload. |
| Evidence | The second Claude review argued that requiring exact quotes was enough. The validator additionally checks at least three words, at most five quotes and duplicate IDs. | Align the prompt and test these constraints. Explain zero scores and evidence limits to reviewers. A matching quote can still be irrelevant. Avoid automatic penalties for repeated evidence across related criteria. |
| Evaluation | The existing run predates these edits. The blind sheet contains 0 human ratings across 108 items and 30 answers. 47 items passed with quote checks, 60 passed with zero and no quote, one was flagged. | Record both prompt templates as a single SHA-256 fingerprint in new runs. Report whether they match current templates. Older runs remain readable with unknown provenance. Never interpret grounding counts as scoring accuracy. |
| Search | The initial review suggested legacy sessions were mislabeled. No example was established. Normal failures set the review flag and pending turns are excluded from the negative filter. | Leave behavior unchanged. Exercise legacy fixtures before proposing a migration. |

## Upgrade order

1. **Before a scoring demo**, rerun the dummy scoring evaluation with the intended Ollama model after restarting the app. Compare flags, zero scores, latency and manually reviewed examples with the prior run. Keep the prior run separately. Only people fill the blind sheet. Agree on acceptance thresholds before measuring agreement and coverage. Add independent graders, short answers, negation, paraphrases and unrelated but verbatim evidence.
2. **Before claiming search quality**, separate bank retrieval from answer search. The stored bank benchmark found 56 of 60 targets first and 60 within five. Add cross-role distractors and a separate judged answer set including no-match queries. Compare vector, hybrid and reranked results on the same examples.
3. **Before real personal data**, define retention and deletion across SQLite, CV storage, derived indexes and backups. Verify deletion, panel permissions, audit records, upload handling, masking and request limits. See HANDOVER section 5 for existing constraints.
4. **Before concurrent deployment**, persist job ownership and retries, test restart during scoring, and monitor stuck turns. Pin the rubric, prompt and model version per turn. Allow authorized retries only for failed attempts, retain previous attempts and preserve every human score. Keep the prototype single-process until recovery and duplicate delivery tests pass.

## Reusable Claude review prompt

Act as skeptical engineering lead debating Codex on Beacon. Read docs/SPEC.md, docs/HANDOVER.md and relevant app, frontend/src and tests only. No edits or private data. Audit findings: exceptions and enqueue/load failures lose manual rubric; scoring prompt omits quote rules; literal grounding cannot ensure relevance; no rescore; legacy search may mislabel empty items; report polling stops on transient failure. Codex proposes persist missing rubric at submission, preserve on failure, align prompts, fix polling, defer rescore until versioning and avoid heuristic grading. Challenge each against actual code and product, propose minimal alternatives and tests. Prioritize all remaining upgrades for local demo vs real use including RAG, evaluation, reliability, UI, privacy, operations. Explicitly identify false positives. Under 450 words.
