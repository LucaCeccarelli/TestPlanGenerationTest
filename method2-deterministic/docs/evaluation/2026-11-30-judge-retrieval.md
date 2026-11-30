# Judge: how the candidates are selected

Date: 2026-11-30. Plan: the version 2 run (`eval/eval_remote_1/eval/plan.json`, 3,231 test cases,
`gemma4:31b`). Judge: `gemma4:31b`, context of 8,192 tokens. Embeddings: `nomic-embed-text`.
Results: `eval/judge_retrieval_exp/` (ignored by git).

## Why

The judge decides whether an official test case is covered, but it only sees a few generated cases:
the candidates. Until now they were the five cases sharing the most words with the official one
(rare words counting more). A matching case worded differently is never shown, and the official
case is then counted as not covered whatever the judge would have said. The question was how much
coverage this hides.

## What was run

1. **Reproducibility.** The first 100 official cases were judged again with the original selection
   (word overlap, 5 candidates). Same candidates, same verdict in all 100 (14 covered both times).
   A difference between two selections is therefore not judge noise.
2. **Combined selection.** All 687 official cases citing the standard were judged with five
   candidates chosen by reciprocal rank fusion of two rankings: word overlap, and cosine similarity
   of embeddings. Only 36 cases kept the same five candidates; their earlier verdict was reused.

## Result

| Selection, 5 candidates | Covered, of 687 |
|---|---|
| Word overlap (original) | 95 = 13.8 % |
| Word overlap and embeddings combined | 118 = 17.2 % |
| Covered by at least one of the two | 133 = 19.4 % |

- 38 cases gained, 15 lost, 80 covered both ways.
- By appendix: mDL 69 to 84, mDL reader 23 to 31, common and certificates 3 to 3.
- Macro average over the 54 cited clauses: 17.0 % to 17.7 %. Half of the gain is in clauses
  8.3.2.1.2.2 and 9.1.2.4.

## Reading it

- The original selection understated coverage. The gain is real but modest; the limit of the
  pipeline is still what it generates.
- Five candidates are too few. In 14 of the 15 lost cases the new list still shares candidates with
  the old one: the case that had matched was pushed out. The union of the two selections reaches
  19.4 %.
- The judge makes mistakes that more candidates expose. At least one gained verdict is wrong (a
  test on `issue_date` accepted for an official case about `birth_date`). As a crude check, the
  judge's reason names the data item of the official case in 27 of 35 gained cases, against 42 of
  66 for cases covered both ways: the gained verdicts do not look worse than the earlier ones, but
  this is a wording check, not a validation.

## Decision

`tools/eval/judge.py` now selects **ten candidates by the combined ranking** by default
(`TPG_JUDGE_RETRIEVAL=hybrid`, `TPG_JUDGE_K=10`). The original setting is
`TPG_JUDGE_RETRIEVAL=lexical TPG_JUDGE_K=5`.

Consequences:

- Every judge figure published so far (version 1: 4.2 %, version 2: 13.8 %) was measured with the
  original setting. A figure from the new setting is not comparable with them: all plans, of the
  three methods, must be judged again with the same setting before any is reported.
- The ten-candidate setting itself has not been measured. The 19.4 % union is what suggests it; the
  value to report is the one a run gives.
- The judge needs the embedding model on the Ollama server (`ollama pull nomic-embed-text`).

## Reproducing

```
tools/eval/exp_retrieval.sh DATA_DIR OUT_DIR      # the two runs above; DATA_DIR holds the plan,
                                                  # the ground truth and the earlier judge results
uv run python tools/eval/compare_judges.py OLD_RESULTS NEW_RESULTS
uv run python tools/eval/retrieve.py PLAN GROUND_TRUTH OLD_RESULTS   # candidates only, no judge
```
