# Agentic Legal Intelligence Platform — Project Specification

## Product definition

Build a lawyer-in-the-loop Indian corporate-law intelligence platform. A person should be able to ask a legal question or provide a supported document, receive research grounded in a bounded collection of statutes, rules, and selected judgments, inspect the evidence and provenance, and decide what to do next.

The platform is broader than contract review. Contract analysis is one way to start a research workflow; it is not the whole product. The project will grow in stages, but all stages below remain in the intended roadmap.

## What the platform will do

1. **Legal research:** take a question, find relevant authorities, synthesize an answer from retrieved text, and show source passages and links.
2. **Document understanding:** extract document type, parties, dates, clauses, obligations, and material facts from text-based PDF, DOCX, or TXT files.
3. **Issue and compliance analysis:** identify a bounded set of legal or corporate compliance issues and show the rules and facts behind each one.
4. **Case-law research:** find selected judgments, identify the court and procedural history, and surface treatment or status information when verified data supports it.
5. **Review and decision:** let the user accept, edit, reject, or flag findings, with an auditable record of those decisions.
6. **Drafting support:** offer clearly labelled draft language based on reviewed templates and sources; the user remains responsible for approving it.

The system must say when the corpus does not answer a question. It must not imply that it contains all Indian law, all judgments, or the current state of every provision.

## Feasible scope and data boundaries

- Jurisdiction: India. Initial domain: central corporate law, beginning with the Companies Act, 2013 and selected applicable Rules.
- Add adjacent statutes such as the Indian Contract Act or Arbitration and Conciliation Act when they are relevant to a supported user task and their source text is checked.
- Build a curated corpus, not a complete national legal database. Do not download or embed a huge collection just because it exists.
- Include judgments in a later build stage using a selected, explainable collection. Store the court, case number/citation, decision date, source URL, case relationships, and any verified treatment/status metadata. Do not claim that a judgment is still good law unless the source supports that claim.
- Prefer primary sources such as India Code, MCA, and official court repositories. A mirror or third-party dataset may help discover or process documents, but its provenance must remain visible and it must not be labelled as the publisher.
- Keep source text, jurisdiction, authority type, dates/effective period, status, ingestion date, and source URL with every indexed record. Mark amendments and superseded text explicitly; never silently blend different versions.
- Use public and synthetic materials during development. Do not send confidential user documents to hosted models or commit them to Git.
- OCR, regional-language legal research, production access control, and external deployment are later capabilities. They remain on the roadmap after the core English-language workflow is reliable.

## Architecture

Use a small number of explicit stages. “Agentic” means the stages have clear responsibilities, structured inputs/outputs, traceable evidence, and controlled routing; it does not require several LLMs to run in parallel.

1. **Supervisor/router:** understand the request, select a supported workflow, and produce a visible research plan. Prefer deterministic routing until a model planner shows measurable value.
2. **Document analysis:** parse supported files and extract facts and document structure without adding facts that are not present.
3. **Legal researcher:** retrieve candidate provisions and judgments from the indexed corpus and return exact source IDs, text, metadata, and ranking details.
4. **Compliance/issue checker:** apply documented checks to extracted facts and retrieved authorities. Keep each check bounded and explainable.
5. **Answer and drafting stage:** synthesize a response or proposed language from the gathered evidence; identify inference and uncertainty.
6. **Verifier:** in code, validate source IDs and exact quoted text against the cited record. Assessing whether a source legally supports a conclusion is a separate semantic or human review task.
7. **Human review:** present the plan, trace, finding, evidence, and limitation; capture decisions and edits.

Start sequentially. Add parallel work only for independent tasks, and measure the latency and quality impact before claiming a benefit. Validate model outputs at each boundary. Record stage names, timings, inputs, source IDs, and outcomes without retaining unnecessary sensitive content.

## Data ingestion and retrieval

- Keep the ingestion pipeline repeatable: discover/download, verify file type and provenance, parse, normalize, split at legal boundaries, attach metadata, embed, and upsert with stable IDs.
- Statute and rule chunks should preserve Act/Rule number, chapter, heading, jurisdiction, year/version, status, and source link. Do not split short provisions unnecessarily; split long ones at paragraph/sub-rule boundaries.
- Judgment chunks should preserve case identity, court, date, paragraph/page, cited authorities, and source URL. Retrieval should be able to return adjacent context without merging unrelated judgments.
- Retrieval experiments begin with dense BGE and the current benchmark. BM25/RRF is available as an experiment; keep the default that performs better on held-out data. Fine-tuning is optional and only follows a representative, human-labelled dataset and a baseline that leaves a meaningful gap.
- Keep raw data and generated indexes local/ignored by Git unless licensing and size permit redistribution. Commit ingestion code, manifests, and instructions.

## Evaluation and ground truth

There is no assumption that a ready-made Indian corporate-law answer benchmark exists. Build the evaluation set from source-linked questions and have a person verify every expected authority and answer. LLM-generated questions can help with coverage but are not ground truth until reviewed.

- Retrieval set: begin with a small development set, then grow to roughly 150–200 reviewed query-to-authority examples where feasible. Split by Act, rule set, judgment, or legal topic so near-duplicate provisions do not leak across train/development/test partitions.
- Answer set: record the expected answer points, required authorities, acceptable alternatives, and abstention conditions. Have a second reviewer label a subset and record disagreements.
- Document set: if document review is evaluated, use synthetic/planted issues plus appropriately licensed public templates. Keep its held-out documents separate from prompt/checklist development.
- Compare the same base model with and without retrieval on the same questions/documents. Add ablations for retrieval and the verifier. Report prompts, model/provider, corpus version, and dates.
- Measure retrieval Recall@k/MRR, source-ID validity, quote-match rate, legal relevance, answer correctness/completeness, abstention quality, issue precision/recall where applicable, reviewer edits/rejections, and latency.
- Treat early results as diagnostic. Do not present targets as achieved results, and do not claim legal correctness from quote matching alone.

## Frontend and user experience

- Primary interface: React + TypeScript web frontend backed by the Python FastAPI service. Streamlit remains a legacy/demo surface until equivalent workflows move over.
- Make corpus coverage and limitations visible. Show the research question, research plan, answer, cited source, exact quote check, full source passage, provenance, and status.
- Support saved research, follow-up questions, feedback, and a review history. Never make a non-functional control look active.
- Keep legal review actions explicit. AI-generated work is a draft; human decisions are recorded separately.
- Provide local setup, API documentation, and a demo mode using public/synthetic materials.

## Current implementation status

- Existing contract code: TXT/DOCX/text-PDF parsing, clause extraction/classification, a bounded contract-review checklist, second-model review, a local decision log, and a Streamlit review UI. This is an existing capability, not the complete product.
- Retrieval: local Chroma with BGE-small dense search, experimental BM25/RRF, selective Vaquill Parquet ingestion, and a 14-query Companies Act retrieval seed. Baseline numbers are diagnostic and the labels are Act-only.
- Provenance: `corpus/manifest.json` records dataset/publisher links, local file SHA-256 hashes, release uncertainty, license/attribution, and coverage limits. `app/rag/corpus_manifest.py` verifies local files; the Vaquill importer can require a matching manifest source and write its provenance into Chroma metadata. The Companies Act selection has 1,192 source rows, of which 1,190 have a section number accepted by the importer.
- Legal research: an initial question-answering function retrieves passages, asks the model to use those passages, filters citations to retrieved sources, and verifies quoted text against the exact cited passage.
- Web/API foundation: FastAPI health, corpus, and research endpoints plus a React/Vite research interface. TypeScript and Python syntax compilation passed; the Vite production bundle could not run in this Windows environment because Application Control blocked Rollup’s native module. The browser flow has not yet been end-to-end verified.
- Data gap: the local MCA Parquet subset is mostly amendment/notification records, not a dependable consolidated Companies Act Rules collection. The manifest records the MCA e-Book Rules source as pending acquisition. The local judgment PDF is not yet verified as an authority. A small retrieval benchmark exists; a human-reviewed answer benchmark does not.
- Vaquill MCA history: 3,584 chunks from Companies Act-referencing notification/amendment records are stored in a separate `mca_regulatory_history` Chroma collection. This is a partial index, carries an explicit not-current-law warning, and is searched by the legal research endpoint as supplemental evidence for Rules-related questions. Official Rules PDFs could not be fetched from India Code in the current environment.
- Not implemented yet: supervisor/router and visible trace, authoritative Rules ingestion, verified judgment retrieval, source-support review for research answers, saved research and persisted frontend feedback, robust human-reviewed benchmarks, full API/UI integration verification, and complete setup/report material.

## Completion roadmap

These are planned stages toward the full project, not items to remove from scope:

1. **Source inventory and Rules ingestion:** map supported topics to authoritative Acts and Rules; obtain a focused MCA Rules set; store publisher links, versions, effective/status fields, and a reproducible manifest; test chunk boundaries and index counts. The source manifest and file-integrity checks are now in place; acquiring the Rules text remains outstanding.
2. **Research workflow and orchestration:** implement visible deterministic plans, explicit stage traces, corpus filters, error/abstention handling, and verified source links in the web app.
3. **Judgment research:** select official-source judgments for the supported topics; ingest case metadata and passages; validate citation identity and track known subsequent treatment; add judgment questions to the benchmark.
4. **Document and compliance workflows:** move supported upload/analysis into the web UI, add a few reviewable corporate compliance checks, and connect findings to the researcher. Keep contract review as one workflow among several.
5. **Verifier and human review:** expand exact citation/quote checks, separate quote validity from legal relevance, persist decisions and feedback, and ensure accepted reports contain only reviewed findings.
6. **Evaluation:** build the reviewed retrieval and answer sets, measure baseline and ablations, analyze failures and reviewer disagreements, and record corpus/model versions.
7. **Frontend completion:** finish saved research, library, feedback/review history, loading/error/empty states, accessibility, responsive behavior, and a clean local demo.
8. **Drafting and case analysis:** add reviewed drafting templates and richer judgment timelines/evidence summaries after the research core is stable.
9. **Delivery:** document the data manifest and ingestion procedure, environment configuration, setup/run steps, known limitations, AI-use disclosure, results, and demo.

## Working agreements

- Revisit this specification when a source is unavailable, a feature proves infeasible, or evaluation shows the scope should change. Explain the reason and record the decision here.
- Keep all law tied to a source and a version. Ask for legal review when the correctness of a rule or label cannot be established from an authoritative source.
- Do not claim comprehensive coverage, verified legal relevance, multi-agent coordination, or production readiness until implemented and measured.
- Push code and documentation changes to the project GitHub branch in focused commits. Keep secrets, user documents, raw datasets, caches, and local vector databases out of Git.
- Disclose AI assistance according to university rules. The project owner should be able to explain the data, legal labels, architecture, limitations, and evaluation.
