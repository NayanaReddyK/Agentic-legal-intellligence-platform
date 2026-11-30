# Indian corporate law retrieval evaluation

## Current seed

`india_corporate_retrieval.jsonl` contains 14 natural-language queries with expected Companies Act, 2013 provisions. The section titles and mappings were checked against the official India Code Act text; rows say `act_heading_checked`. These remain **Act-only labels**, not a complete ground-truth set for questions that also depend on Rules or forms. An independent legal review is still needed before treating them as final.

`india_corporate_retrieval_candidates.jsonl` adds 13 question-to-section candidates, bringing the review pool to 27. Their primary Act sections were checked against official India Code search extracts and confirmed in the local index. Questions were narrowed where needed; related Act sections and Companies Rules are recorded separately. The new rows are marked `assistant_source_reviewed_pending_human`. This is not human verification: verify relevance/currentness, review the listed Rules, and index them before treating any Rule-dependent label as complete. The metrics script continues to use the original 14-row file by default. Do not combine these candidates into a scored benchmark until a human reviewer accepts or corrects each label.

The local MCA tranche currently contains notifications and amendment fragments, rather than a complete consolidated set of the applicable company Rules. Its rows also lack direct publisher URLs and carry Vaquill mirror links. Do not label every matching fragment as a relevant current rule. The Ministry’s [Act and Rules e-book](https://www.mca.gov.in/content/mca/global/en/acts-rules/ebooks/rules.html) is the official route for the consolidated rules; expand the corpus from there before adding rule-level gold labels. For incorporation, MCA’s [SPICe+ filing FAQ](https://www.mca.gov.in/content/mca/global/en/help-faq/faqs/company-services/incorporation/spiceplus-linked-filings.html) confirms the current forms/workflow, which are not fully represented by the Act-only labels.

## Run the BGE baseline

From the repository root, with the project environment and local Chroma index available:

```powershell
python -m eval.retrieval_metrics
```

The evaluator reports Recall@k and MRR@k for the requested k values and prints the rank and retrieved Act/section labels for each query. It uses dense BGE by default. An experimental dense + BM25 reciprocal-rank fusion mode is available with `--mode hybrid`; dense remains the default because this seed scored higher with dense-only retrieval. `--output path.json` saves the run details.

The evaluation measures retrieval only. It does not test answer generation, citation correctness, or fine-tuning.

## Initial diagnostic run (28 Nov 2026)

| Mode | Recall@1 | Recall@3 | Recall@5 |
|---|---:|---:|---:|
| Dense BGE | 71.4% | 78.6% | 85.7% |
| Dense + BM25 (RRF) | 28.6% | 71.4% | 78.6% |

These scores use the 14 Act-only labels and are diagnostic only. The initial hybrid setup ranked broad MCA forms and regulations too highly for several Act-focused questions, so dense BGE remains the default. The two run records preserve per-query ranks and retrieved provisions.

## Keep the evaluation honest

- Use official sources for relevance labels; the Vaquill mirror is a convenience copy.
- Keep the query text separate from retrieved passages. Avoid writing a query by copying the answer’s statutory wording.
- Record every relevant provision, not only the first plausible section.
- Split future development and held-out questions by Act or legal topic, not by random rows from the same section.
- Preserve a dated baseline before changing the embedding model, retrieval settings, or corpus.

## Candidate review and diagnostic run

The 13 candidates have been checked against the Companies Act text on India Code. Two compound questions now include their additional Act provisions as retrieval labels: section 129 includes section 133, and section 184 includes section 189. Candidate labels remain `assistant_source_reviewed_pending_human`; this source review does not replace human legal verification. Related Rules are listed on the candidates but are not represented as retrievable labels because the current Chroma corpus does not contain a separately structured, complete Rules corpus. Scores on the candidate file therefore measure Act retrieval anchors only, not complete answers to Rules-dependent questions. Do not treat them as final ground-truth metrics.

Latest dense BGE run (1 December 2026):

| Dataset | Queries | Recall@1 | Recall@3 | Recall@5 | MRR@5 |
|---|---:|---:|---:|---:|---:|
| Existing Act-only seed | 14 | 71.4% | 78.6% | 85.7% | 76.4% |
| New Act-anchor candidates | 13 | 69.2% | 76.9% | 84.6% | 75.0% |

These are separate query sets, so the scores are descriptive and not a controlled before/after comparison. The candidate run found the target Act anchor within the top five for 11/13 queries. It missed section 8 and section 139. Full per-query runs are saved in `current_seed_dense_2026-12-01.json` and `candidate_act_anchor_dense_2026-12-01.json`. The labels remain pending human review; Rules-dependent answer quality was not measured.
