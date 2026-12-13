# Indian Legal Intelligence Platform — System Flow

This diagram is a presentation-friendly map of the current implementation. Read the overview first, then use the research and document-review diagrams to explain each workflow in more detail.

## 1. System overview

```mermaid
flowchart LR
  User([Lawyer / Clerk / Admin]) --> UI[React + TypeScript workspace]
  UI --> Auth[Sign in and role-aware UI]
  Auth --> API[FastAPI service]

  UI --> ResearchUI[Legal Research screen]
  UI --> MatterUI[Matters and Documents screen]
  ResearchUI --> ResearchAPI[Research and corpus endpoints]
  MatterUI --> MatterAPI[Matters, documents, analysis, drafting APIs]

  API --> AuthZ[JWT authentication + matter membership checks]
  AuthZ --> SQL[(SQLite by default<br/>PostgreSQL when configured)]
  ResearchAPI --> Retrieval[Legal research and retrieval]
  Retrieval --> Chroma[(Persistent ChromaDB<br/>statutes + optional MCA history)]
  Retrieval --> LLM[OpenAI-compatible LLM endpoint]
  Retrieval --> Vaquill[Optional Vaquill API<br/>regulatory / case search]
  MatterAPI --> PrivateFiles[(Private uploaded files)]
  MatterAPI --> Parser[Text extraction + clause segmentation]
  Parser --> MatterAPI
  MatterAPI --> LangGraph[LangGraph document workflow]
  LangGraph --> LLM
  LangGraph --> Chroma
  MatterAPI --> SQL
  LangGraph --> SQL

  Ingest[Corpus ingestion scripts] --> Chroma
  LocalData[Selected local Vaquill Parquet<br/>and official Rules PDFs] --> Ingest

  ResearchAPI --> UI
  MatterAPI --> UI
```

## 2. Legal research: question to cited answer

```mermaid
flowchart TD
  Q[User enters a legal question] --> RUI[React submit handler]
  RUI --> RAPI[POST /api/research<br/>validate question and k]
  RAPI --> Service[answer_legal_question]
  Service --> MainSearch[Main Chroma collection: statutes]
  MainSearch --> BGE[Encode question with BGE-small]
  BGE --> Dense[Dense vector search in Chroma]
  Dense --> Enough{No results or<br/>weak best distance?}
  Enough -- Yes, up to 2 retries --> Reformulate[LLM rewrites query]
  Reformulate --> MainSearch
  Enough -- No / retry limit --> Trigger{Rules, amendments,<br/>regulations, or case query?}

  Trigger -- Rules/history terms --> LocalHistory[Optional local MCA history collection<br/>BGE + BM25 rank fusion]
  Trigger -- Regulatory terms and API configured --> RemoteRegs[Optional Vaquill regulatory search]
  Trigger -- Case-law terms and API configured --> RemoteCases[Optional Vaquill case search]
  Trigger -- Otherwise --> Merge
  LocalHistory --> Merge[Deduplicate and merge up to k sources]
  RemoteRegs --> Merge
  RemoteCases --> Merge

  Merge --> Evidence{Any source passages?}
  Evidence -- No --> Abstain[Return no-source abstention]
  Evidence -- Yes --> Synthesis[LLM answers using only retrieved passages]
  Synthesis --> QuoteCheck[Check every quoted citation<br/>against its source text]
  QuoteCheck --> SupportCheck[Second LLM checks answer support<br/>against cited passages]
  SupportCheck --> Save[Save question, answer, citations,<br/>limits, and workflow trace in SQL]
  Abstain --> Save
  Save --> Display[Show answer, limitations,<br/>workflow, and expandable citations]
  Display --> Feedback[Optional user feedback]
  Feedback --> Save

  Fallback[If BGE cannot initialize:<br/>main search falls back to BM25-only] -.-> MainSearch
  Hybrid[Hybrid BGE + BM25 mode exists,<br/>but the main QA path currently requests dense mode] -.-> MainSearch
```

### Research notes for presenters

- The primary local index is the Chroma collection named `statutes`.
- BGE-small dense search is the normal retrieval mode for legal Q&A.
- BM25 is used as a fallback if the BGE encoder cannot load. A hybrid search mode is implemented, but the main legal-answer function currently calls dense mode.
- MCA history is a separate optional local collection containing notification/amendment fragments; it is not represented as consolidated current Rules.
- Vaquill API searches are optional and only attempted when configured and when query terms match the regulatory or case-law triggers.
- The answer model is instructed to use retrieved passages only. Exact quote checking is code-based; semantic support checking is a separate LLM call.

## 3. Matter document: upload to lawyer-approved report

```mermaid
flowchart TD
  M[User opens an authorized matter] --> Upload[Upload PDF, DOCX, or TXT]
  Upload --> Permission[Require editor-level matter access]
  Permission --> Validate[Check extension, empty file,<br/>and maximum size]
  Validate --> Store[Write to private matter folder<br/>and compute SHA-256]
  Store --> Extract[Extract text by page<br/>PyMuPDF / pypdf; optional OCR fallback]
  Extract --> Segment[Detect numbered clause headings<br/>or use full text as one clause]
  Segment --> Persist[Save file reference, version,<br/>preamble, clauses, page counts in SQL]
  Persist --> Human[Lawyer chooses review task<br/>and optional PII redaction]
  Human --> Analyze[POST /documents/{id}/analyze]
  Analyze --> Access[Require editor-level access<br/>and reject OCR-needed documents]
  Access --> Run[Create AgentRun = running]
  Run --> Redact{PII redaction selected?}
  Redact -- Yes --> Mask[Mask email, PAN, Aadhaar,<br/>phone, and IFSC in analysis copy]
  Redact -- No --> Intel
  Mask --> Intel[LangGraph: document intelligence]

  Intel --> Route{Selected task}
  Route -- Metadata only / no clauses --> Report[Generate draft report]
  Route -- Contract review --> Contract[Review selected clause types<br/>with retrieved statute sources]
  Route -- Full review --> Contract
  Route -- Compliance check --> Compliance[Evaluate structured rules<br/>against document facts]
  Route -- Case analysis --> Case[Extract parties, claims,<br/>timeline, evidence gaps, issues]
  Contract --> More{Full review?}
  More -- Yes --> Compliance
  More -- No --> ValidateFindings
  Compliance --> ValidateFindings[Validate / combine findings]
  Case --> ValidateFindings
  ValidateFindings --> Report

  Report --> Save[Save findings, draft report,<br/>and completed AgentRun in SQL]
  Save --> Audit[Write audit event]
  Audit --> Review[Lawyer reviews findings:<br/>accept, reject, or edit]
  Review --> Approve[Lawyer approves report]
  Approve --> Final[Approved report and review history<br/>remain attached to the matter]
```

### Document-review notes for presenters

- The original uploaded file is stored outside the public frontend directory. Its parsed text and clause structure are stored in the database metadata.
- Clause splitting is heuristic: numbered headings must match the expected pattern and sequence. If no headings match, the entire text becomes one “Full text” clause.
- OCR support is optional. If a PDF extractor successfully opens a scanned PDF but returns empty text, the current parser can mark it `needs_ocr` without invoking the OCR fallback.
- PII redaction is opt-in. It creates masked copies for the analysis workflow; it does not overwrite the original uploaded file.
- Reports start in `draft` status. A lawyer/admin review action is required to approve them.

## 4. Corpus preparation: local legal data to searchable index

```mermaid
flowchart LR
  Parquet[Selected Vaquill Open India Law<br/>Parquet files on disk] --> VaquillScript[ingest_vaquill.py<br/>explicit title filters]
  RulesPDF[Official Companies Act Rules PDF<br/>listed in source manifest] --> RulesScript[ingest_rules_pdf.py<br/>preview / dry-run / ingest]
  VaquillScript --> Normalize[Normalize records and metadata]
  RulesScript --> Split[Split rules and chunk long text]
  Normalize --> Chunk[Prepare passage-sized documents]
  Split --> Chunk
  Chunk --> Embed[BGE-small embeddings<br/>CLS pooling + L2 normalization]
  Embed --> Chroma[(ChromaDB persistent collections)]
  Chroma --> Statutes[statutes collection<br/>primary local search]
  Chroma --> History[mca_regulatory_history<br/>optional supplemental history]
  Manifest[Corpus manifest] -. source path, publisher,<br/>hash and usage notes .-> Normalize
  Manifest -. source provenance .-> Split
```

The local ingestion scripts work from files already present on disk; they do not fetch the large Vaquill dataset automatically. The manifest records source provenance and file checks, while Chroma stores the text, metadata, and vectors used at query time.

## 5. Main technologies and their roles

| Area | Technology | Role |
|---|---|---|
| Frontend | React, TypeScript, Vite | Login, research, matter workspace, results and review controls |
| API | FastAPI, Pydantic | Request validation and HTTP endpoints |
| Relational data | SQLAlchemy with SQLite by default; PostgreSQL configurable | Users, matters, documents, findings, reports, reviews, and audit records |
| Vector index | ChromaDB | Persistent legal passages and vector retrieval |
| Embeddings | BAAI/bge-small-en-v1.5 via Transformers/PyTorch | Encodes legal questions and source passages |
| Lexical retrieval | rank-bm25 | Fallback and hybrid/history retrieval support |
| Workflow orchestration | LangGraph | Routes document analysis tasks through the configured review nodes |
| Language model | OpenAI-compatible endpoint configured by environment | Query reformulation, answer generation, document analysis, and checks |
| Document parsing | PyMuPDF, pypdf, python-docx; optional OCR libraries | Extracts text from uploaded PDFs, Word files, and text files |

```
