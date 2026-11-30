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
