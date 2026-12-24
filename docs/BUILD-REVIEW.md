# Interview Beacon build review

22 December 2026 · Supervised local demo with fictional applications

**Decision.** Use the demo to show how reviewers can inspect evidence and record separate opinions. Keep real applicants out. No independent human ratings have been collected for the 108-item scoring evaluation. A matching quote alone cannot establish scoring accuracy.

## Review panel

Three research tracks collected 124 observations. After merging HireVue, Mercer Mettl and Canditech across categories, 121 products remain. The sample includes 45 employer interview tools and 76 adjacent assessment or preparation tools. See the individual citations and feature decisions in the searchable report. This is a desk comparison using vendor material and secondary sources. No hands-on competitor testing or market-share inference was performed.

| Question | Competing proposals | Decision and reason |
| --- | --- | --- |
| What should candidates practice? | Sample technical problems or a communication exercise | An independent review caught overlap between draft examples and real criteria. Use role-specific handoffs and clarification exercises. Keep practice drafts out of the submission. |
| When should reviewers see feedback? | Show evidence immediately or let people score independently | Keep the evidence view and add Score first. Reviewers can enter scores before revealing feedback. This voluntary display option does not enforce blinding at the API or on the session list. |
| What should search optimize? | More results or fewer irrelevant answers | Preserve relevance ordering and SQL filters. Require semantic support for weak two-term matches. Allow one strong paraphrase when no result survives. Do not rank candidates. |
| How should the demo handle outages? | Wait for a model response or preserve human review | Keep the masked answer, validate the saved rubric and allow manual scoring. Reject mismatched snapshots rather than exposing unrelated criteria. |

## Engineering rating

These are reviewer judgments on the local demo, with a maximum of two per category. The first reviewer scored the starting build 7. The challenge round scored it 8.25. A final review after fixes and testing scored it 9.

| Area | Start | Final | Evidence and remaining limits |
| --- | ---: | ---: | --- |
| Candidate experience | 1.5 | 2 | Mobile application, unscored practice, submission and completion in Chrome. Browser reload warnings depend on browser behavior. |
| Panel review | 1.5 | 1.75 | Two separate sign-ins, saved scores after reload, explicit reveal, delayed-save regression test. Optional hiding only. |
| Reliability | 1.5 | 1.75 | Startup ordering, manual fallback and an outage run. Single server process assumption remains. |
| Retrieval evidence | 1.5 | 1.75 | New development and separate validation sets. The labels are synthetic and small. |
| Operations | 1 | 1.75 | Preflight, a built UI and a local model run. No sustained load test. |
| **Total** | **7** | **9** | **Local demonstration only** |

## Search evidence

| Set | Top result correct | Average recall at five | Precision across returned results | Correct empty results | Filter violations |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development before | 10/16 | 62.5% | 84.6% | 5/6 | 0 |
| Development after | 12/16 | 75.0% | 100% | 6/6 | 0 |
| Separate validation | 16/19 | 84.2% | 94.4% | 7/8 | 0 |

The validation author created 15 answers and 27 queries without seeing the tuning examples or cutoffs. The benchmark calls answer search directly. HTTP behavior and masking have separate tests. A query about backups retrieved a connection pooling answer. Three paraphrases had no result. Keep this set out of further tuning. The bank retrieval benchmark measures a different task.

## Checks and reproduction

- 370 backend tests passed with 95% statement coverage for app. 82 frontend tests passed. TypeScript, the production build, Ruff and formatting passed. Seven Fast Refresh warnings remain.
- Headless Chrome used a 390-pixel candidate viewport, a temporary SQLite database, one dummy question and two independent logins. Both reviewers saved different scores, reopened the report and revealed the results. Repeated with Ollama pointed at an unavailable loopback port. No draft marker was sent. This checks the workflow, not the correctness of the model's suggested grade.
- Graphify ran locally on a source-only mirror. The refreshed map contained 1,581 nodes and 4,360 edges. Two test files yielded no symbols. The graph is a navigation aid and does not prove runtime behavior.

From the repository root with the project environment active, run the commands below. The retrieval checks require cached models. Preflight needs the local demo servers and Ollama, or use its offline option.

```powershell
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test -- --pool=threads
python -m pytest -q --cov=app
python -m scripts.eval_answer_search
python -m scripts.eval_answer_search --holdout
python -m scripts.demo_preflight
python -m scripts.build_market
```

## Reusable master prompt

Review Interview Beacon for a supervised local technical interview demonstration. Read PRODUCT.md and docs/SPEC.md. Use Graphify to select source files with a bounded query budget. Keep personal data, tokens and application records out of research and code maps. Use ECC orchestration, market research and verification practices.

1. Assign separate researchers to employer interviewing, assessments and adjacent preparation tools. Gather more than 100 distinct products. Record feature, source, category and Beacon-specific recommendation per observation. Merge aliases and disclose indirect sources.
2. Have a challenger inspect the recommendations for answer leakage, reviewer anchoring and unnecessary automation. Compare alternatives against the same product constraints and list the evidence that would change each decision.
3. Assign disjoint edits and tests. Preserve human decisions, separate scores, masking, approved rubrics and local operation. Freeze retrieval thresholds before a separate evaluator creates validation cases.
4. Rate candidate flow, panel workflow, reliability, retrieval evidence and demo operations out of two each. Run normal and unavailable-model paths with dummy data. Fix reproducible failures and repeat independent review. Never inflate the rating or use demo readiness as hiring validation. Report residual gaps and stop when further claims require new human evidence.
