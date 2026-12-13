# Software Requirements Specification and Implementation Handoff

## Agentic Legal Intelligence Platform for Indian Corporate Law

**Document purpose:** Give a new engineer or coding assistant enough verified project context to continue implementation without confusing planned work with completed work.  
**Repository reviewed:** `NayanaReddyK/Agentic-legal-intellligence-platform`  
**Review date:** 1 December 2026  
**Working branch:** `codex/indian-law-ingestion`  
**Latest branch commit observed:** `ef09342` — `Search Vaquill MCA amendments for rule questions`

## 1. Executive summary

This is an early-stage, local-first Indian legal research and intelligence platform. The intended product is broader than contract review: it should let a user ask a legal question, inspect retrieved law and provenance, analyze supported documents, review findings, and eventually research selected judgments and corporate compliance issues. It is designed as lawyer-in-the-loop decision support, not an autonomous legal decision maker.

The repository already contains a working foundation: a FastAPI legal research API, a React/TypeScript research screen, local ChromaDB indexes, a BGE-small embedding encoder, Vaquill Open India Law ingestion, a separate searchable collection of Vaquill MCA notification/amendment fragments, exact quote-to-source checking, and an older Streamlit contract-review workflow.

**The app is not a complete or legally validated platform.** The indexed Vaquill central-legislation subset focuses on the Companies Act, 2013 and is not independently certified current. The Vaquill MCA file is present and used as supplemental historical/amendment evidence; it is not a consolidated Companies Rules corpus. The repository does not yet have verified consolidated Rules or a usable verified judgment-search workflow. Existing retrieval metrics are small, diagnostic, and not human-approved ground truth. No BGE fine-tuning implementation or demonstrated fine-tuning is present.

The next work should make Vaquill ingestion and retrieval transparently reproducible, complete a bounded authoritative Rules corpus, trace queries through evidence and answer generation, strengthen human-reviewed evaluation, then finish document/compliance/judgment workflows and the frontend. Do not start by pretending the full national corpus or legal validation already exists.

**Documentation drift to fix:** the current `SPEC.md` still says the Vaquill history collection is not searched by the legal research endpoint. That statement is stale relative to `app/agents/legal_research.py`, `app/rag/search.py`, and the UI/README changes at the latest branch commit. Update the status section of `SPEC.md` when this handoff is next revised.

## 2. Product vision and boundaries

### 2.1 Product goal

Build a lawyer-in-the-loop research assistant for Indian law, initially bounded to central corporate law. A user can ask a question, receive a response tied to retrieved source passages, inspect the provision text and its origin, see uncertainty or coverage gaps, and decide what to do next. Over time, the same research core should support selected case-law research, document understanding, compliance issue spotting, and reviewed drafting assistance.

The project is not only a contract-review agent. Contract review is a legacy capability and a possible workflow within the broader platform.

### 2.2 Initial scope

- **Jurisdiction:** India.
- **Initial domain:** central corporate law, beginning with the Companies Act, 2013 and selected applicable rules.
- **Corpus approach:** small, curated, source-linked collections. Completeness of all Indian law is neither claimed nor required.
- **Users:** legal researchers, lawyers, company/compliance professionals, and project evaluators. No authenticated role system is implemented yet.
- **Language:** English-language materials initially.
- **Deployment:** local development/demo. Production deployment, security review, and service-level guarantees are out of scope for the current build.

### 2.3 Explicit exclusions and safety boundaries

- Do not state or imply that all Indian statutes, rules, judgments, or current amendments are indexed.
- Do not call a Vaquill amendment/notification fragment the complete current wording of a Rule.
- Do not state that a judgment remains good law unless verified subsequent-treatment data supports that statement.
- Do not present exact quotation matching as proof that the authority legally supports the answer.
- Do not send confidential user documents to hosted LLM services in the development workflow; do not commit secrets or user documents.
- OCR, multilingual research, complete national coverage, accounts/access control, and production deployment are future work.
- LLM outputs and drafts require human review; they are not legal advice or a substitute for professional judgment.

## 3. Requirements and current implementation

Status terms: **Implemented in code** means a corresponding path exists in this checkout; **partially implemented** means a basic path exists but required coverage, persistence, validation, or integration is missing; **planned** means the project specification calls for it but no complete feature path was verified; **not verified** means the repository contains hints/artifacts but end-to-end behavior was not established in this review.

| ID | Requirement | Current status | Evidence / limitation |
|---|---|---|---|
| FR-01 | Accept a legal question and return source-grounded research | Partially implemented | `POST /api/research`; BGE search, prompt synthesis, source allow-list, quote check. This was not run end-to-end in this review. |
| FR-02 | Search the Vaquill Companies Act subset | Implemented in code; corpus bounded | Local Parquet and corpus manifest identify a 1,192-row Act selection (1,190 rows with a section number). The local file release identity and currentness are unverified. |
| FR-03 | Ingest and search Vaquill MCA notifications/amendments | Partially implemented and indexed | Importer and separate `mca_regulatory_history` index. Manifest reports 3,584 indexed chunks out of a 4,129-row dry-run match; 564 matched rows lacked section numbers. Not consolidated/current Rules. |
| FR-04 | Search legal text by dense BGE embeddings | Implemented in code | `BAAI/bge-small-en-v1.5`, locally loaded, normalized embeddings, Chroma cosine collection. Runtime/API behavior needs repeatable verification. |
| FR-05 | Support BM25/hybrid search | Partially implemented | `search(..., mode="hybrid")` fuses dense and BM25 rankings using RRF, but legal research endpoint currently requests dense mode; hybrid is not proven as production/default or benchmark winner. |
| FR-06 | Show provenance and corpus coverage | Partially implemented | Manifest and `/api/corpus`; UI shows corpus count/history note and source metadata when available. Provenance quality differs by dataset; MCA history has no publisher `source_url` in the Parquet selection. |
| FR-07 | Verify citations against retrieved evidence | Partially implemented | Citation IDs are restricted to retrieved source IDs and exact contiguous quotations are checked. Semantic support, legal currency, and authority applicability are not verified by this check. |
| FR-08 | Abstain when evidence is insufficient | Partially implemented | Empty-retrieval path abstains and prompt requests an empty citation list when sources do not answer. Abstention quality has no human-reviewed benchmark. |
| FR-09 | Display research workflow trace | Partially implemented | API returns scope/retrieve/synthesize/verify workflow steps; React displays a process trace. It is not yet a full supervisor/router trace, and runtime UI/API verification remains outstanding. |
| FR-10 | Ingest consolidated current Companies Rules | Not implemented | PDF importer and manifest plan exist, but selected Rules PDFs are absent locally and marked pending acquisition. Official retrieval had access problems; no currentness-certified Rules index exists. |
| FR-11 | Search verified judgments | Not implemented | A local `percept_dmark_2006.PDF` exists, but its source, text, legal identity, and case-law indexing were not verified. No judgment retrieval workflow was confirmed. |
| FR-12 | Analyze uploaded documents in the primary web app | Partially implemented / legacy | Parser, document analysis, contract review, Streamlit UI, SQLite decisions, and report helpers exist. Upload analysis is not integrated into the React/FastAPI workflow. |
| FR-13 | Support review decisions and durable research feedback | Partially implemented | Legacy contract workflow persists review decisions in local SQLite. React recent questions are in-memory only; saved research, durable feedback, and library are disabled/not implemented. |
| FR-14 | Fine-tune BGE on legal query/passage data | Not implemented | No training loop, training pairs, trained checkpoint, or fine-tuning comparison was found in the repository evidence reviewed. |
| FR-15 | Evaluate retrieval and answer correctness | Partially implemented | 14-query Act-only seed and 13 Act-anchor candidates have saved dense runs. Labels are not final human-approved ground truth; no answer correctness benchmark was established. |
| FR-16 | Use selected reviewed templates for legal drafting | Planned | No complete reviewed-template drafting workflow was verified. |

## 4. Architecture as implemented

### 4.1 Current request path

1. React collects a research question and sends JSON to FastAPI `POST /api/research`.
2. FastAPI validates question length and requested result count.
3. `answer_legal_question` searches the `statutes` Chroma collection using normalized BGE embeddings.
4. For queries matching a Rules/history keyword pattern, it also searches the separate `mca_regulatory_history` collection. That search uses BGE ranking plus a BM25 ranking fused with reciprocal-rank fusion; explicit Rule-number queries receive an exact Rule-number filter when matching records are available.
5. Retrieved records are supplied as the permitted evidence to the configured chat model. The system prompt states that Vaquill MCA records are notification/amendment fragments and must not be treated as complete current Rules.
6. The response parser accepts citations only when the model returns a retrieved source ID and an exact contiguous quote found in that source text. Invalid citations are removed and noted in the limitation.
7. FastAPI returns the answer, citations, limitation, abstention flag, quote-check status, and workflow steps. React displays the response, trace, and source cards.

**Important implementation detail to revisit:** the current legal research function merges statute and history hits by BGE distance, but history BM25-only entries can have no distance and are assigned a fallback sort value. Review ranking/fusion behavior before trusting mixed-source ordering. History lookup is keyword-triggered, not a general legal-instrument router.

### 4.2 Main components and technology

| Area | Technology / implementation |
|---|---|
| API | Python, FastAPI, Pydantic |
| Web client | React 18, TypeScript, Vite, Lucide icons |
| Earlier UI | Streamlit |
| Vector database | ChromaDB persistent local database under `chroma_db/` |
| Embeddings | `BAAI/bge-small-en-v1.5`, Transformers + PyTorch, CLS pooling, L2-normalized vectors |
| Lexical retrieval | `rank-bm25`, reciprocal-rank fusion in experimental paths |
| Corpus formats | Vaquill Apache Parquet files; PDFs parsed with PyMuPDF (`fitz`) |
| Document extraction | Project parser supports text, DOCX, and text-layer PDF paths; OCR is not a verified capability |
| Local review state | SQLite (`legal_assistant.db`) for legacy contract-review decisions/logs |
| LLM service | OpenAI-compatible chat client configured by `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, optional `REVIEW_MODEL`; exact provider/model should be set from environment and not hard-coded into this report |
| Evaluation | JSONL retrieval labels, Python metric scripts, saved JSON run outputs |
| Runtime | Python environment (`venv`) and Node/npm frontend. Python dependency pins are in `requirements.txt`; frontend package manifest and lockfile are checked in. |

No BGE fine-tuning, multi-agent parallel orchestration, production cloud vector DB, user account system, or deployed service was verified.

### 4.3 Repository map

| Path | Role |
|---|---|
| `SPEC.md` | Product definition, architecture principles, corpus boundaries, evaluation plan, and broad roadmap. |
| `app/main.py` | FastAPI app, request/response schemas, health/corpus/research routes. |
| `app/agents/legal_research.py` | Research orchestration, prompt construction, citations, quote checking, corpus inventory. |
| `app/rag/search.py` | Chroma/BGE dense retrieval, BM25/RRF experiment, Vaquill MCA history search. |
| `app/rag/embeddings.py` | Local BGE encoder. |
| `app/rag/ingest_vaquill.py` | Manifest-aware Vaquill Parquet importer and source-link synchronization. |
| `app/rag/ingest_rules_pdf.py` | Preview/ingestion code for rule-numbered PDFs; requires local PDF files. |
| `app/rag/corpus_manifest.py` | Corpus source inventory and local file integrity checking. |
| `app/rag/citation_checks.py` | Exact quote/source validation helper. |
| `app/agents/doc_analysis.py` | Contract metadata, clause classification, and missing-clause analysis. |
| `app/agents/contractreview.py` | Legacy clause review and finding generation. |
| `app/agents/review_agent.py` | Finding citation/applicability checks and report rendering; this file has a local uncommitted modification at review time. |
| `app/pipeline.py`, `app/core/parser.py` | File parsing and contract-analysis orchestration. |
| `app/core/store.py` | SQLite review history and append-only decision log. |
| `streamlit_app.py` | Earlier contract-review interface. |
| `frontend/src/App.tsx` | React legal-research UI and API calls. |
| `frontend/src/styles.css` | Research UI styling. |
| `eval/` | Retrieval query labels, metrics, saved runs, review notes. |
| `corpus/manifest.json` | Source, provenance, file hashes, selection, and limitations. |
| `data/` | Local raw legal documents and Vaquill Parquet files (keep out of Git unless the project deliberately resolves licensing/size). |
| `chroma_db/` | Local vector indexes (do not commit). |

## 5. Data and ground truth

### 5.1 Data currently present

- `data/vaquill/in_central_legislation.parquet` — Vaquill Open India Law central-legislation data. The manifest records a Companies Act, 2013 selection of 1,192 rows, with 1,190 having a section number accepted by the importer. The dataset describes rows as in force, but the local snapshot release identity is not cryptographically verified and this is not independent certification of current law.
- `data/vaquill/in_mca_regulations.parquet` — 46,477-row Vaquill MCA regulations Parquet. It contains MCA notifications and amendment fragments, not consolidated Rules. The manifest says 5,142 rows reference the Companies Act, 2013, 4,129 rows match the importer dry-run filter, and the partial history index contains 3,584 chunks. These counts differ because the pipeline's actual filter/section-number/import eligibility narrows the selection. Reconcile these counts and document the exact filter during future ingestion work.
- `data/raw/statutes/` — local PDFs named for the Arbitration and Conciliation Act, 1996; Indian Contract Act, 1872; and Specific Relief Act, 1963. Their ingestion status/currentness was not independently checked in this review; do not assume each is searchable without inspecting the index.
- `data/raw/cases/percept_dmark_2006.PDF` — local case-related PDF. Case identity, source provenance, extraction quality, and index presence are unverified.
- `data/raw/statutes/company_rules/` — no Rules PDFs were listed locally during this review. Rule-set entries in the corpus manifest remain pending acquisition.

Vaquill dataset source and attribution are recorded in `corpus/manifest.json`. The manifest records CC BY 4.0 for the dataset compilation/metadata and separately cautions that underlying legal text retains its own legal status. Preserve required attribution. Do not commit raw files or local Chroma indexes without an explicit licensing/size decision.

### 5.2 Ground-truth state

There is no complete, human-reviewed Indian corporate-law answer benchmark in the repository. The 14-query seed and 13-query candidate set are **retrieval diagnostics**: their labels target Act sections, candidates remain pending human review, and Rules-dependent completeness is not measured. A source-heading check is not a substitute for a lawyer or domain reviewer confirming the expected authorities and answer.

Build evaluation data by manually verifying each query, expected Act sections/Rules/judgments, accepted alternative sources, key answer points, and conditions where the system should abstain. Split by Act, Rules instrument, judgment, or legal topic—not random rows from one statute. Keep a held-out evaluation file that is not used to tune prompts or retrieval.

## 6. Evaluation evidence currently available

The saved BGE dense run dated 1 December 2026 reports:

| Dataset | Queries | Recall@1 | Recall@3 | Recall@5 | MRR@5 | Interpretation |
|---|---:|---:|---:|---:|---:|---|
| Existing Act-only seed | 14 | 71.4% | 78.6% | 85.7% | 76.4% | Descriptive retrieval diagnostic; section labels only. |
| New Act-anchor candidate set | 13 | 69.2% | 76.9% | 84.6% | 75.0% | Descriptive, pending human label review; 11/13 target Act anchors appeared within top five. |

These query sets are different and do not form a controlled before/after experiment. They do not measure answer correctness, completeness, legal relevance, rule retrieval, case retrieval, citation support, or user acceptance. The earlier project discussion mentioned an 86.4% citation-support number, but this review did not establish a reproducible current benchmark or source for that figure; treat it as unverified until its code, data, denominator, and metric definition are documented.

## 7. Functional requirements for the target system

### 7.1 Legal research

- Accept a natural-language question and state the jurisdiction/domain scope used.
- Produce a deterministic or clearly logged research plan and retrieval workflow.
- Retrieve relevant Act sections, Rules, and selected judgments from the indexed corpus with exact source identity and ranking metadata.
- Display the answer, exact supporting passages, publisher/mirror links, publication/effective dates when known, corpus warnings, and uncertainty.
- Filter or abstain when requested jurisdiction, instrument, date, or subject lies outside indexed coverage.
- Clearly separate verbatim source text from model inference and synthesis.
- Never label a source current unless version/status verification supports that label.

### 7.2 Corpus ingestion and updates

- Ingest from a manifest-tracked source, verify bytes/hash/file type, record download/source time and attribution, parse text, normalize, split by legal structure, assign stable IDs, embed, and upsert idempotently.
- Preserve Act/Rule/case identity, jurisdiction, publisher, URL, source version, effective period/currentness status, section/rule/paragraph identifier, and file checksum on each indexed record where available.
- Distinguish principal text, amendments, corrigenda, notifications, and superseded text; never silently combine fragments into a purported consolidated current instrument.
- Provide dry-run preview with extraction quality, chunk boundaries, counts, and warnings before writes.
- Make indexing reproducible from raw files and configuration; document deletion/rebuild behavior.

### 7.3 Citation verification and human review

- Check source ID membership and exact quote match in code.
- Track semantic support/relevance separately from quote validity; use structured rules and human review rather than equating exact text with correctness.
- Let a human accept, edit, reject, or flag a finding and preserve an audit record.
- Label AI-generated material as draft and show the underlying evidence and reviewer action.

### 7.4 Document, compliance, case law, drafting

- Document extraction should capture document type, parties, dates, clauses, obligations, and facts without inventing missing data.
- Compliance checks should be narrow, explicit, versioned, explainable, and linked to evidence and applicability assumptions.
- Judgment research should store case name/citation, court, case number, decision date, procedural history, source link, relevant paragraphs, cited authorities, and verified subsequent treatment when available.
- Drafting should use reviewed templates and source-linked propositions, label output as a draft, and require human approval.

## 8. Non-functional requirements

- **Traceability:** Each answer must identify the retrieved source records, retrieval method, and validation status.
- **Reliability:** API errors should be clear and should not silently fabricate a successful answer when data/model services fail.
- **Reproducibility:** Record corpus manifest version/hash, embedding model, retrieval settings, LLM provider/model, and evaluation date for each benchmark run.
- **Privacy:** Keep secrets, confidential files, and local indexes out of source control; document where external inference sends content.
- **Performance:** Measure actual local response and ingestion latency before setting targets; no service-level target is currently established.
- **Maintainability:** Keep ingestion, search, answer synthesis, validation, and UI responsibilities separated and easy to inspect.
- **Accessibility:** Keyboard access, labels, contrast, responsive layouts, and clear loading/error/empty states are required before frontend completion.
- **Legal currency:** Display source/version and currentness limitations prominently. A passing software test is not a legal validation.

## 9. Configuration, setup, and operating notes

### 9.1 Required configuration

The LLM client reads `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, and optionally `REVIEW_MODEL` from local environment configuration. Keep actual secret values private; `.env` must never be printed, copied into handoff material, or committed. The encoder loads the BGE model from the local Hugging Face cache (`local_files_only=True`), so a fresh machine may need to acquire/cache the model before running.

### 9.2 Local development commands

From repository root, activate the existing Python environment and start the API:

```powershell
.\venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In a second terminal, start the web client:

```powershell
cd frontend
npm install
npm run dev
```

Default UI URL is usually `http://127.0.0.1:5173`; API docs are at `http://127.0.0.1:8000/docs`. `FRONTEND_ORIGINS` can override allowed local origins; `VITE_API_BASE_URL` can override the API base.

The repository's `SPEC.md` and `frontend/README.md` contain additional operational context. Reconfirm all commands and installed dependencies on another machine before treating them as portable setup instructions.

## 10. Current project completion snapshot

This is a feature-by-feature snapshot, not an invented percentage:

- **Research prototype:** basic API, UI, BGE dense retrieval, LLM synthesis, quote check, abstention path, and workflow display exist in code.
- **Vaquill use:** local dataset files, manifest, import path, Companies Act subset, and separate partial MCA history index are present. The MCA history search path is connected to Rules-related questions. The exact corpus/index snapshot should be rebuilt or audited before relying on it on another machine.
- **Authoritative Rules:** incomplete; no consolidated Rules PDFs were present in the listed local data files and the manifest marks acquisition pending.
- **Judgments:** not operationally verified; one local PDF is not enough to claim judgment research.
- **Contract/document review:** older standalone Streamlit/Python workflow exists; primary React web integration and quality evaluation remain incomplete.
- **Evaluation:** two small retrieval diagnostic sets and saved results exist; no approved ground truth for answer correctness.
- **Production readiness:** not ready. Authentication, deployment, security/privacy review, robust monitoring, and comprehensive corpus update controls are not implemented.
- **Fine-tuning:** not started and not currently justified by verified evaluation evidence. Establish a larger reviewed baseline and identify a meaningful retrieval gap before considering it.

### Local Git state observed at review

The branch `codex/indian-law-ingestion` matched `origin/codex/indian-law-ingestion` at `ef09342`. The worktree also had a modified `app/agents/review_agent.py` and untracked `app.zip`, `chroma_db.zip`, and `pdfchecker.py`. These items were not included in the branch commit observed. Preserve and inspect them before any cleanup or broad staging; do not use `git add .` without reviewing the diff and ignore rules. The current SRS deliverables should be committed in a focused docs-only commit if the project owner chooses to publish them.

## 11. Prioritized execution plan

### Phase 0 — Establish a reproducible baseline

1. Inspect `git diff` for `app/agents/review_agent.py`; identify whether it is intentional user work and preserve it.
2. Confirm `.gitignore` excludes `.env`, `data/`, local ChromaDB, model caches, SQLite user data, and generated documents containing sensitive text.
3. Run corpus manifest verification and inspect actual Chroma collection names/counts/metadata without exposing secrets.
4. Confirm the API and frontend start, and run one real research question through the UI. Record errors, retrieved source IDs, citations, quote checks, and the current corpus version.
5. Do not overwrite/commit raw legal data or local DB files. Avoid staging unrelated ZIPs or helper scripts until their owner/purpose is known.

### Phase 1 — Make Vaquill ingestion genuinely auditable

1. Reconcile manifest counts (5,142 act-reference rows, 4,129 dry-run matches, 564 missing section identifiers, 3,584 indexed chunks) against the actual filter and skip logic; include a deterministic report.
2. Verify local Parquet hashes and source licensing/attribution; clearly separate the dataset release claim from verified local snapshot identity.
3. Inspect representative Companies Act records and compare selected provisions to India Code. Keep the Vaquill record metadata/provenance and show that source identity in citations/UI.
4. Decide deliberately whether other statutes in the Parquet are in scope; only index them after checking quality, metadata, deduplication, stable IDs, and source fields.
5. Keep notification fragments in their own type/collection. Improve filtering/ranking so records are used as amendments/history, not as substitute Rules text.

### Phase 2 — Obtain a bounded authoritative Rules corpus

1. Start with the Rules instruments needed by the reviewed evaluation topics: Incorporation; Share Capital and Debentures; Management and Administration; Accounts; Audit and Auditors; and Meetings of Board and its Powers.
2. Acquire PDFs or machine-readable files from MCA/India Code using a reproducible and permitted route; record exact title, issuing notification, revision/effective date, URL, and checksum.
3. Reconcile principal text and subsequent amendments into an explicitly versioned current text, or index each amendment separately and abstain on current consolidated wording. Never label a principal 2014 notification as current without amendment review.
4. Preview text extraction and rule boundaries, manually inspect samples, then ingest with stable `instrument_id`, `Rule N`, provenance, and currentness metadata.
5. Add query filters by legal instrument and distinguish Rule 3 of one Rules instrument from Rule 3 of another.

### Phase 3 — Validate retrieval and answers with human ground truth

1. Create a small expert-reviewed development set and held-out test set spanning multiple instruments/topics.
2. For every question, document required authorities, acceptable alternatives, answer points, scope assumptions, and abstention cases; have a second reviewer adjudicate a subset.
3. Measure Recall@k/MRR, wrong-instrument retrieval, source ID validity, exact quote match, semantic support, answer correctness/completeness, abstention quality, and latency separately.
4. Compare dense BGE with hybrid BM25/RRF and simple metadata filters under the same fixed corpus/questions.
5. Only consider fine-tuning if a stable, representative benchmark shows a material retrieval gap that data/model changes can plausibly fix. Keep the held-out test split grouped by Act/Rules/case/topic.

### Phase 4 — Build selected judgment research

1. Select a small set of official-source judgments directly relevant to supported company-law topics.
2. Verify case identity, citation, court, date, text extraction, paragraph boundaries, and source URL; keep provenance with every chunk.
3. Add retrieval filters and fields for court/date/citation and provide adjacent paragraphs.
4. Do not assert subsequent treatment/good-law status until supported by verifiable sources.
5. Add cases to the reviewed benchmark, including procedural and negative examples.

### Phase 5 — Complete product workflows

1. Define an explicit deterministic research plan/router and expose stage outcomes in UI/API.
2. Integrate selected document analysis into the React/API flow; test text PDF/DOCX/TXT, unsupported scans, and size/error handling.
3. Add a few narrow compliance checks with applicability assumptions, source links, and human review controls.
4. Persist research sessions, user feedback, and review history with privacy and retention design.
5. Implement research library and saved research controls only when their API/storage behavior exists.
6. Add reviewed drafting templates after source retrieval and evaluation are reliable.

### Phase 6 — Prepare a credible release/demo

1. Make clean-machine setup reproducible, including embedding model setup, environment template without secrets, corpus build instructions, and data licensing notes.
2. Verify API/UI flows, error states, accessibility, and responsive layout.
3. Publish a transparent evaluation report with exact corpus/model/run versions, denominators, labels, and limitations.
4. Conduct privacy/security review before any hosted deployment; ensure user uploads do not enter Git, logs, or unauthorized model providers.
5. Demo only supported jurisdictions/instruments and state corpus gaps.

## 12. Definition of done

The project can claim a functioning research MVP only after a fresh local setup can (a) rebuild or verify the documented corpus from the manifest, (b) submit an in-scope question through the frontend/API, (c) show relevant versioned source passages and provenance, (d) verify citation IDs and quote text, (e) abstain for missing/out-of-scope evidence, and (f) pass an independently reviewed held-out benchmark with limitations reported. This still would not mean production readiness or legal advice capability.

The project can claim case-law capability only after judgment identity/provenance and case retrieval are verified. It can claim current Rules research only after the relevant current versions and amendment histories are checked against official sources. It can claim fine-tuning benefit only after a controlled evaluation shows improvement over the same baseline and held-out test set.

## 13. Handoff instructions for Claude or the next coding assistant

Use this document as project context, but inspect the current checkout before changing files. Treat `SPEC.md`, `corpus/manifest.json`, the source code, saved evaluation artifacts, and Git status as the authoritative project evidence; report contradictions instead of silently choosing one. Preserve existing uncommitted work. Do not assume data is indexed just because a PDF/Parquet exists, or that an index is current because a source dataset says `in_force`.

Recommended first task: audit the Vaquill data-to-answer chain in a clean, reproducible run. Show which Parquet rows are selected, how many chunks enter each Chroma collection, which source metadata is retained, and the actual citations returned for a representative Act question and a Rules-history question. Then address any code/index mismatch before adding new features. After that, proceed to authoritative Rules acquisition and human-reviewed evaluation.

Avoid broad rewrites, bulk downloads, BGE fine-tuning, production deployment, and committing databases/raw data until the source, benchmark, licensing, privacy, and integration questions are resolved. Make small commits on a task branch and summarize changed files, evidence, verification, and remaining risks.

### Suggested first prompt to Claude

> Read `SRS_PROJECT_HANDOFF.md` and `SPEC.md` completely. Inspect the current Git status before modifying anything and preserve all existing local changes. Start with a read-only audit of the Vaquill-to-Chroma-to-API-to-UI path. Verify the actual collection names/counts and trace one Companies Act question and one Rules/amendment-history question end to end. Do not download or commit datasets, indexes, secrets, or user documents. Report discrepancies between code, manifest, index, and UI, then propose the smallest next implementation step with a verification plan. Do not claim legal correctness from exact quote matching.

## 14. Source files to consult

- `SPEC.md` — full product intent, boundaries, architecture principles, evaluation, and roadmap.
- `corpus/manifest.json` and `corpus/README.md` — corpus files, provenance, hashes, counts, acquisition status, and import procedure.
- `eval/RETRIEVAL_EVAL.md`, `eval/india_corporate_retrieval.jsonl`, and `eval/india_corporate_retrieval_candidates.jsonl` — current retrieval evaluation scope and caveats.
- `app/rag/ingest_vaquill.py`, `app/rag/search.py`, `app/agents/legal_research.py`, `app/main.py`, and `frontend/src/App.tsx` — present research path.
- `frontend/README.md` and `requirements.txt` — setup and dependency references.

---

**End of handoff SRS.** This document reflects the repository as inspected on 1 December 2026; re-check code, corpus manifest, local data, and Git state before relying on it after later changes.
