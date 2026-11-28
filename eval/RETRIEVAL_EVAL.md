# Indian corporate law retrieval evaluation

## Current seed

`india_corporate_retrieval.jsonl` contains 14 natural-language queries with expected Companies Act, 2013 provisions and the official India Code act page. These are **provisional labels** (`seed_needs_human_review`), not a final legal ground-truth set. Check the exact answerability and relevant provisions against the linked official source before using the scores to compare models or make project claims. Some questions may also be answered by applicable MCA rules, so add those provisions as relevant labels when the official source supports them.

## Run the BGE baseline

From the repository root, with the project environment and local Chroma index available:

```powershell
python -m eval.retrieval_metrics
```

The evaluator reports Recall@k and MRR@k for the requested k values and prints the rank and retrieved Act/section labels for each query. It evaluates the current dense BGE search path; it does not test answer generation, citation correctness, BM25, or fine-tuning.

## Keep the evaluation honest

- Use official sources for relevance labels; the Vaquill mirror is a convenience copy.
- Keep the query text separate from retrieved passages. Avoid writing a query by copying the answer’s statutory wording.
- Record every relevant provision, not only the first plausible section.
- Split future development and held-out questions by Act or legal topic, not by random rows from the same section.
- Preserve a dated baseline before changing the embedding model, retrieval settings, or corpus.
