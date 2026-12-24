# Independent release review · 23 December 2026

Reviewed changes through 1532d46. Subsequent fixes are in the working tree. The [register](AUDIT-REGISTER.md) covers 54 original findings and 20 follow-up items.

## Live demo decision

The application, API, model inventory, bank and frontend checks passed locally. The read-only panel setup check found no position assignment for an active reviewer. The panel will appear empty. An administrator must confirm the correct reviewer and position before granting access to applications and original CVs. No permissions were changed by this review.

Run `python tasks.py panelist list` to inspect account assignments. After confirming a mapping, use `python tasks.py panelist assign <username> <REQ-id>`. Then run `python -m scripts.demo_preflight`. The check counts assignments and does not certify that an individual reviewer has the intended access.

## Changes verified

- New application creation commits the token digest with the application. Matching retries rotate the token without extending expiry. A replay after expiry returns 409. Reloading the interview still clears browser access.
- Panel comparison reports disabled parsing, timeouts and text or passage limits. Manual verification remains necessary for scans, long documents and missed matches.
- The purge CLI reports a nonzero exit after partial file or vector failure. Purge tests ran on temporary databases. No live data was purged.
- The comparison report and README now reference the December 23 scoring run. Human agreement remains unmeasured.

## Evidence

437 backend tests passed with 94% statement coverage. All 102 frontend tests, the build and type checking passed. Eight Fast Refresh warnings remain. Live Chrome checks in an isolated database included assigned reviewers, candidate tokens, manual scoring with the model unavailable, online scoring, score history, two-document comparison and shortlist persistence. The checks exercised application behavior without establishing hiring validity.

The next review should cover recovery after a lost browser token, assignment and access history, retention across backups, parser isolation, the three missed holdout queries and independent human scoring. Use fictional data only.
