# Project Checklist and Work Queue

**Reviewed:** 3 December 2026  
**Repository:** `NayanaReddyK/Agentic-Legal-Intellligence-Platform`  
**Branch:** `codex/indian-law-ingestion`  
**Latest commit on branch:** `ef09342`  
**Important:** the working tree now contains a large set of newer, uncommitted changes. This checklist distinguishes code present locally from work that has been committed or verified.

## How to read the checklist

- `[x]` Code or data is present in the current working copy. This does not by itself mean it has been tested or is legally validated.
- `[~]` A partial implementation exists, but integration, coverage, security, or verification is incomplete.
- `[ ]` Not implemented, or not sufficiently evidenced in the repository.

## What is already in place

### Committed foundation

- [x] FastAPI application with health, corpus inventory, and legal research routes.
- [x] React/TypeScript/Vite legal research screen.
- [x] Local ChromaDB and BGE-small dense retrieval code.
- [x] Vaquill Open India Law Parquet data and importer for the Companies Act, 2013 subset.
- [x] Separate partial Chroma collection for Vaquill MCA notifications/amendment fragments; the legal research path searches it for Rules-related questions and labels its limitations.
- [x] Corpus manifest with source links, file hashes, attribution, coverage claims, and limitations.
- [x] Citation source-ID filtering and exact quote-to-source matching.
- [x] Experimental BM25/RRF retrieval path.
- [x] Legacy TXT/DOCX/PDF contract-analysis flow, Streamlit review UI, and local SQLite review decisions.
- [x] Small retrieval diagnostic datasets and saved runs for Companies Act section retrieval.

### Newer code in the local working tree, not yet committed

- [x] Authentication API: login, short-lived JWT access tokens, hashed rotating refresh tokens, logout/revocation, user lookup, and admin user management.
- [x] Role checks for admin, lawyer, and clerk; matter membership and owner/editor/viewer permissions.
- [x] SQLAlchemy persistence models for users, matters, memberships, documents, findings, agent runs, reports, reviews, audit logs, refresh tokens, and research records.
- [x] SQLite local fallback and PostgreSQL Docker Compose configuration.
- [x] Matter API for creating/listing matters, assigning members, and reading the matter audit trail.
- [x] Private upload/download API for PDF, DOCX, and TXT, with extension/size checks, SHA-256, parser metadata, clause segmentation, and OCR-required status.
- [x] Document analysis API that stores agent runs, findings, and draft reports; supports a `redact_pii` option.
- [x] LangGraph supervisor for metadata extraction, contract review, compliance screening, case-file analysis, evidence validation, and report generation.
- [x] Structured compliance rule library and a mixture of deterministic checks and LLM checks.
- [x] Case-file analysis that extracts parties, procedural timeline, claims, evidence map, and legal issues from an uploaded case document.
- [x] Drafting API and template library for template-filled draft documents, DOCX export, and issue-linked clause redlines with a bounded recheck.
- [x] Persistent research history and feedback endpoints.
- [x] Optional Vaquill API client for live regulatory-document and case-result snippets, plus a script to snapshot legislation/regulatory change feeds.
- [x] React login, matter workspace, document upload, review/drafting controls, research history, and feedback UI are represented in code.
- [x] New test files cover auth/RBAC, matter isolation, documents, workflow, compliance, case analysis, drafting, research history, and Vaquill API normalization.

**Verification status for the new code:** it is present, but this review did not execute the tests or run the complete application in a browser. Do not describe these new features as verified until that happens.

## What is still incomplete or unverified

- [ ] Current/consolidated Companies Rules corpus from an authoritative source. Existing Vaquill MCA records are amendment/notification fragments and cannot establish complete current Rule text.
- [ ] Verified judgment corpus and judgment retrieval with official case source URLs and treatment history. Case-file analysis is document extraction; it is not the same as legal case-law research.
- [ ] Reliable, human-reviewed retrieval and answer ground truth across multiple Acts, Rules instruments, and case-law topics.
- [ ] A reproducible end-to-end run proving how current Parquet files become Chroma records and how the UI presents retrieved citations.
- [ ] Confirmed integration between newly added frontend, APIs, LLM service, local database, and Chroma corpus.
- [ ] Production-safe authentication configuration and removal/gating of demo credentials from the UI.
- [ ] Independent semantic/legal review of generated compliance findings, case-file extractions, research answers, and draft language.
- [ ] Complete privacy/security policy for uploads, LLM transmission, access logs, retention, deletion, backups, and hosted use.
- [ ] Fine-tuning of BGE. No training loop or tuned checkpoint is present; it should remain out of scope until stronger ground truth shows a material retrieval gap.
- [ ] Production deployment, monitoring, accessible UI review, and full release/demo documentation.
- [ ] Refresh `SRS_PROJECT_HANDOFF.md` and its DOCX copy: they describe the earlier code snapshot and do not yet include the authentication, matters, document, workflow, and drafting additions now in the working tree.
- [ ] Decide what to do with the local modified/untracked files before committing. Do not bulk-stage them: current status includes user modifications, archives, a local database, and newly added source/tests.

## Start-to-finish: what happens when someone uses the app

### A. Server startup

1. `python -m uvicorn app.main:app ...` imports the FastAPI app.
2. The app registers authentication, matters, documents, and analysis routers, configures local CORS, and exposes health, corpus, and research routes.
3. During FastAPI lifespan startup, SQLAlchemy creates missing relational tables in the configured database. `DATABASE_URL` selects a database; otherwise the code uses local SQLite (`nyaya_app.db`). PostgreSQL can be started using `docker-compose.yml`.
4. Demo users and matters are added by a separate `python -m app.db.seed` step; the server startup does not itself seed them.

### B. Sign-in and matter access

1. The React app shows the login screen and calls `/auth/login`.
2. The API verifies the password hash, issues a JWT access token and a random refresh token, and stores only the refresh-token hash.
3. The client stores tokens/user details in browser `localStorage` and sends the access token as a Bearer header for protected API routes.
4. Each protected matter/document route checks the user's role and membership permission. Matter access is deny-by-default for users who are not members; audit records are written for key operations and denied access.
5. The UI contains demo account shortcuts with fixed development credentials. This must be treated as local-demo behavior, never as production authentication.

### C. Uploading and preparing a document

1. A user opens a matter and uploads a PDF, DOCX, or TXT document.
2. The API checks matter editor access, allowed extension, non-empty content, and the configured maximum byte size.
3. The file is stored under a private local upload directory with a sanitized filename and SHA-256 hash. A database `Document` record stores matter ID, version, file key, hash, status, and extracted metadata.
4. The parser extracts per-page text from TXT/DOCX/PDF and segments numbered clauses, retaining page ranges when available. If no text is extractable, the document is marked as needing OCR; analysis is blocked until OCR is handled.
5. PII redaction is optional and uses regular expressions for common Indian identifiers (email, PAN, Aadhaar, phone, IFSC). It is a limited mask, not full anonymization.

### D. Running a document workflow

1. The UI asks the API to analyze the document with a task such as contract review, compliance check, full review, case analysis, or metadata-only.
2. The API checks matter editor permission and creates an `AgentRun` with status `running`.
3. The LangGraph supervisor extracts metadata, classifies clauses, finds missing clauses/inconsistencies, and builds an obligations register.
4. It routes the request to contract review, compliance, case-file analysis, or a short metadata/report path. Full review runs contract review then compliance.
5. The contract reviewer uses clause-type-specific pinned statute sections and semantic retrieval, asks the LLM to assess the clause, and passes proposed findings through citation/applicability validation. Compliance uses `corpus/compliance_rules.json`, deterministic applicability checks, deterministic text checks, and model checks for other rules. Case analysis asks the model to structure facts from the uploaded case document.
6. The workflow assembles findings and a draft Markdown report. The API stores findings, report, run status, and an audit record. A lawyer can edit/accept/reject findings and approve a report through API routes.
7. Drafting endpoints use the curated `corpus/drafting_templates.json`, fill slots/placeholders, optionally generate a clause redline, run a bounded clause recheck, and export DOCX marked as a draft.

**Boundary:** document case analysis reads a case file supplied by the user. It does not by itself retrieve or verify judgments from court databases.

### E. Asking a legal research question

1. React posts the question and `k` to `/api/research`. Login is optional for submitting research; when a valid user token is supplied, the record is linked to that user. Research history and feedback require authentication.
2. The research agent searches the local `statutes` Chroma collection using BGE-small. It can reformulate the query and retry when no hits are found or the best distance is weak.
3. A Rules/history keyword match triggers a search of `mca_regulatory_history`; the search combines dense BGE and BM25/RRF results. The records are flagged as amendment/notification evidence, not consolidated current Rules.
4. If `VAQUILL_API_KEY` is configured, selected regulatory or case-law keywords also trigger live Vaquill API lookups. This returns regulatory document excerpts or judgment snippets. The Vaquill API is a supplemental retrieval provider; it does not automatically ingest/replace the local Chroma corpus. A returned case hit requires a snippet; case metadata may lack a direct source URL, and subsequent treatment is not verified.
5. Retrieved passages are labelled `S1`, `S2`, etc. The configured OpenAI-compatible LLM receives only the question and these passages and returns an answer plus proposed source IDs and exact quotations.
6. Code rejects unknown source IDs and quotations that do not occur in the source text. A second LLM semantic-support check may flag unsupported synthesis. **The support checker currently fails open when it cannot parse/obtain a verifier response, so it is not a hard correctness guarantee.**
7. The API stores the question, response, citations, workflow, and abstention result in `ResearchRecord`; if logged in, it associates the record with that user. The UI displays the answer, trace, citations, source warnings, and feedback controls.

### F. What is not one combined flow yet

- Legal research is a separate question-answer flow; it does not automatically create a matter, attach an answer to a matter, or feed that answer into document findings.
- The LangGraph workflow is for uploaded documents. The live Vaquill judgments endpoint is for snippet search. Neither amounts to an indexed and independently verified Indian judgment corpus.
- Compliance rules are a curated screening checklist over the document, not a complete implementation of Indian corporate law.
- Exact quote matching confirms textual presence only. It does not prove that the provision is current, applies to the user's facts, or supports the legal conclusion.

## Prioritized work queue

Work top to bottom. A queue item moves to done only after its acceptance checks are met and its code is reviewed. Keep each item in a focused branch/commit; preserve the current worktree while planning.

### Q0 — Establish current working-tree baseline

- [ ] Review all current diffs and untracked files with the project owner; identify user changes, archives, local DBs, and intended source/tests.
- [ ] Update the SRS handoff to include the current local feature set, mark it uncommitted/unverified, and regenerate the DOCX only after its content is stable.
- [ ] Confirm `.gitignore` behavior for `.env`, upload storage, model caches, Chroma DB, SQLite DBs, and generated data. Keep secrets and raw datasets out of any commit.
- [ ] Write down a clean-start sequence for DB selection, migrations/table creation, optional demo seeding, API, frontend, model cache, and Vaquill key.

**Done when:** another developer can tell which features are in GitHub versus only in the local working copy, and can start the system without copying private data/secrets.

### Q1 — Secure and verify the new auth/RBAC slice

- [ ] Replace the implicit insecure JWT secret fallback with explicit development-only handling and fail-closed production configuration.
- [ ] Gate/remove demo users and fixed credentials outside local demo mode; ensure demo seed command is clearly development-only.
- [ ] Review browser token storage/refresh behavior, logout, suspended users, role checks, matter isolation, and anonymous research-feedback ownership.
- [ ] Run the new auth/RBAC tests and fix any failures; add/adjust tests only as needed for discovered gaps.
- [ ] Confirm uploads and analysis endpoints enforce correct permission levels and never permit cross-matter access.

**Done when:** authentication and matter isolation scenarios pass in a clean test database, and no default credential/secret path can be mistaken for production-ready behavior.

### Q2 — Verify the complete matter-to-document workflow

- [ ] Start backend/frontend and walk the UI: sign in, list/create matter, upload PDF/DOCX/TXT, view/download document, analyze, inspect findings, edit/accept/reject a finding, approve a report, and inspect audit trail.
- [ ] Verify unsupported file, oversized file, empty file, encrypted/broken file, and scanned PDF behavior.
- [ ] Check that file storage stays private, filenames/path resolution are safe, and parse errors do not leave orphaned upload artifacts or misleading database rows.
- [ ] Confirm redaction behavior in an LLM-bound sample and document its limitations; never treat regex redaction as complete anonymization.
- [ ] Check how finding/report revisions and audit entries behave after repeated edits or reruns.

**Done when:** the workflow succeeds end-to-end for representative files and authorization/error cases are visible and correctly scoped.

### Q3 — Audit research retrieval and answer quality

- [ ] Rebuild/inspect actual local Chroma counts and trace one Act question, one Rules/amendment question, one regulatory query, and one case-law query end-to-end.
- [ ] Verify whether local indexes match the manifest, importer filters, and Vaquill rows; reconcile 5,142 Act-reference rows, 4,129 dry-run matches, and 3,584 indexed history chunks.
- [ ] Verify live Vaquill API behavior, quota/error handling, source links, snippet/full-document limitations, and data returned when the API key is absent.
- [ ] Fix or explicitly document fail-open semantic support verification; do not label the result “verified support” if verifier unavailable.
- [ ] Check source deduplication/fusion across dense, history, and live API results, and ensure workflow trace accurately reports the retrieval sources.
- [ ] Compare dense versus hybrid retrieval using the same reviewed, held-out queries.

**Done when:** corpus and retrieval origin are visible for every hit, live and local records are distinguishable, and behavior is reproducible with/without Vaquill credentials.

### Q4 — Complete the bounded Companies Rules corpus

- [ ] Acquire the priority Companies Rules instruments from authoritative MCA/India Code sources.
- [ ] Record publisher, source URL, title, notification/version date, effective date/status, checksum, and attribution in the manifest.
- [ ] Review amendment history and decide whether a current consolidation can be established; otherwise store each notification as history and abstain on “current Rule” wording.
- [ ] Preview PDF text extraction and Rule boundaries, manually inspect samples, ingest with instrument-specific IDs, and compare sample chunks to the official source.
- [ ] Add instrument/date filters and UI warnings for outdated or fragment-only texts.

**Done when:** the supported Rules instruments have an auditable version policy and representative rule-level retrieval checks pass human review.

### Q5 — Build real evaluation ground truth

- [ ] Have a knowledgeable reviewer label expected sections, Rules, judgments, key answer points, alternative authorities, and abstention conditions.
- [ ] Split by Act/Rules instrument/judgment/topic, not random examples, and preserve a frozen held-out set.
- [ ] Evaluate retrieval, wrong-instrument ranking, citation ID validity, quote match, semantic support, answer completeness/correctness, abstention, and latency separately.
- [ ] Reproduce the reported baseline metrics and resolve the prior 86.4% citation-support number's dataset, code, and denominator.
- [ ] Use evaluation results to decide whether to improve data/chunking/filters/hybrid retrieval before considering BGE fine-tuning.

**Done when:** reported results can be reproduced and reviewed labels are kept separate from generated/unreviewed candidates.

### Q6 — Establish judgment research (separate from case-file analysis)

- [ ] Select a bounded set of official-source judgments for supported company-law questions.
- [ ] Verify case identity, citation, court, date, text, paragraphs, URL, and subsequent treatment source.
- [ ] Decide whether to use Vaquill API as a discovery/snippet layer, local archived text, or both; retain provenance and license boundaries.
- [ ] Add judgment-index ingestion/retrieval, filters, adjacent paragraph context, and case-law evaluation queries.

**Done when:** a user can retrieve judgment passages with traceable source identity and the app does not make unsupported “good law” claims.

### Q7 — Harden and integrate product features

- [ ] Integrate legal research records into matters when appropriate and define ownership/retention for anonymous research.
- [ ] Ensure supervisor paths preserve validation for compliance and case-analysis findings, not only contract-review findings.
- [ ] Review the compliance rule library with a legal-domain reviewer; distinguish document-policy checks from actual legal requirements.
- [ ] Review template provenance, jurisdiction assumptions, fallback language, redline behavior, and all exported drafts.
- [ ] Add durable user-facing status, error, loading, empty, and permission-denied states; check responsive layout/accessibility.
- [ ] Clarify API schemas, route prefixes, OpenAPI docs, migrations, structured logging, and operational setup.

### Q8 — Release/demo readiness

- [ ] Run the full test suite in clean local SQLite and PostgreSQL configurations; record actual command, environment, and results.
- [ ] Complete browser-based workflow checks and a fresh-machine setup rehearsal.
- [ ] Review privacy, secrets, upload retention/deletion, external model calls, rate limits, backups, and production CORS before deployment.
- [ ] Prepare a demo corpus and evaluation report that accurately states coverage and legal limitations.
- [ ] Push only reviewed, intended source/docs/tests in focused commits. Do not include `.env`, uploaded documents, Parquet/PDF datasets, local vector DBs, local DBs, or arbitrary ZIP archives.

## Immediate next task

Start with **Q0**: reconcile the current uncommitted feature set and refresh the SRS so the handoff reflects today's code. Then **Q1** should verify the newly added authentication and access-control paths before the system is shown beyond a local demo.

---

This queue is a repository-local backlog, not an external issue tracker. Update its status as work is verified; keep unverified code marked partial.
