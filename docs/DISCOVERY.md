# Comparing applications in Interview Beacon

Use fictional profiles and documents only. Open [Compare applications](http://127.0.0.1:5173/panel/discover) and sign in as a panelist.

1. Choose a position. Only assigned postings are listed, including closed positions still on the board.
2. Leave the topic empty to check each posted requirement. Alternatively enter a technical query such as SQL query optimization.
3. Inspect CV excerpts and numbered answers. Use the report to verify context and access the original CV. The terms displayed are literal mentions. A passage can discuss a skill without demonstrating it.
4. Select two or three applications for side-by-side comparison. Missing evidence appears explicitly. Reviewers can select across pages. Changing the search clears the comparison.
5. Add or remove applications from your personal shortlist. Use **My shortlist only** to return to the saved applications for that position. Each reviewer controls their own list. These actions neither notify applicants nor change interview scores or application status.

## Scope and evidence

The database selects ten applications at a time by position and optional shortlist, newest first. A search retrieves relevant passages for each application on that page. Every application on the page stays listed: there is no evidence-only filter, because a search can miss a real skill (an application with no match says to review the original). The main sessions list also enforces assignments. Historical sessions without profiles are hidden. The unit is an application. The system does not merge separate applications from one person.

The panel verifies the original file length and SHA-256 before extraction. A local child process reads the first eight PDF pages or the main DOCX XML up to 2 MiB. Extraction stops at 16,000 characters. Each parser has a four-second deadline and runs with a 256 MiB limit on Windows and Linux. PDF images require manual review. The panel reports timeouts separately and warns about the character and passage limits. Set BEACON_CV_PARSING=0 before server startup to skip CV extraction. The parser does not perform OCR or scan for malware. Process limits offer no guarantee against malicious files.

Known identifiers from the application are removed from extracted text before Presidio masking. Masking is fallible. The CV stays outside the scoring LLM. Original uploads and profiles remain on disk under existing storage rules. Masked excerpts and discovery embeddings exist for the request. The answer index is separate. The UI keeps comparison state in memory and the database stores shortlist membership by reviewer and application.

Each query and excerpt goes through local MiniLM retrieval. BM25 and cosine similarity rankings are combined using reciprocal rank fusion separately for each application and source type. The cross-encoder reranks the leading three passages per group. Search examines up to 100 CV chunks and 40 chunks per interview answer. It displays at most one CV and one answer excerpt per requirement. CV line numbers refer to extracted non-empty lines and may differ from the original layout.

The current default is all-MiniLM-L6-v2 with ms-marco-MiniLM-L6-v2. Retrieval uses a positive reranker logit, substantial term overlap, or a multi-term semantic match with a cosine threshold of 0.40 with overlap and 0.46 without. A single shared term on a two-term search requires a cosine of 0.35 for the lexical fallback. These provisional cutoffs are model-specific. Re-evaluate before substituting another model. No BGE or alternate vector database benchmark has been performed.

## Synthetic retrieval checks

| Set | Correct excerpt | Correctly empty |
| --- | --- | --- |
| Initial development run | 7 / 13 | 5 / 5 |
| Same queries after tuning | 13 / 13 | 5 / 5 |
| Separate synthetic cases | 8 / 11 | 5 / 5 |

The initial run over-masked Tableau and dropped relevant paraphrases. The revised evaluation preserves Tableau as a technical term. The separate set missed infrastructure as code, observability and monitoring, and deployment of machine learning models. A reviewer should check the original source even if discovery finds nothing.

Run `python -m scripts.eval_discovery` and `python -m scripts.eval_discovery --holdout` from the project root. These use fictional text lines and the local model configuration. Inspect the query-by-query evidence in `results/discovery.json` and `results/discovery_holdout.json`. The original result is archived in `results/discovery_baseline.json`. These small authored sets assess excerpt retrieval only. They do not establish candidate suitability or grading accuracy.

Chrome verification used a temporary database with a synthetic PDF and DOCX, two submitted interview answers and an unavailable scoring endpoint. It covered the job requirements view, SQL search, aligned comparison, mobile width, saving and removing a shortlist entry and reauthentication.

## API

All four endpoints require panel bearer authentication and disable response caching. Discovery shares the panel search rate budget. It accepts searches in POST bodies to keep queries out of URLs.

- `GET /discovery/jobs` lists reviewable postings.
- `POST /search/candidates` accepts req_id, optional q, shortlisted_only and offset.
- `GET /shortlist` lists the signed-in reviewer's saved session IDs.
- `PUT /shortlist/{session_id}` accepts an explicit boolean selected. Repeating a request is idempotent.

The prototype has no panel assignment restrictions. Before use with real people, restrict access by assignment, implement deletion and retention controls, isolate parsing, scan files, validate masking and obtain independent evaluation data.
