"""Evaluation: for each official test case, retrieve the closest generated test cases, then ask the
model whether any of them verifies the same thing. Writes eval/judge_results.json.

The judge sees TPG_JUDGE_K candidates (default 10), retrieved as TPG_JUDGE_RETRIEVAL says: hybrid
(default), lexical or dense (see retrieve.py). The first evaluations used lexical retrieval and 5
candidates; docs/evaluation/2026-11-30-judge-retrieval.md gives the measurement behind the change.
TPG_JUDGE_REUSE names an earlier results file: a verdict is copied from it, with no model call, when
the official case gets exactly the same candidates as it had there.

This figure is never reported alone. The judge is drawn from the same model family as the generator,
which the literature shows inflates scores through self-preference, and the retrieval in front of it is
lexical, so it caps what the judge can even see. `match_structural.py` is the model-free counterpart and
`summarise.py` prints the two side by side.
"""
import json, os, pathlib, sys, time
from pydantic import BaseModel
from tpg.llm import OllamaLLM, load_dotenv
from retrieve import case_text, query_text, sources, top_candidates

class Verdict(BaseModel):
    covered: bool
    best_candidate: str | None = None
    reason: str

PROMPT = """You compare an official conformance test case against candidate generated test cases.

OFFICIAL TEST CASE
Purpose: {purpose}
Test scenario: {scenario}
Expected results: {expected}

CANDIDATE GENERATED TEST CASES
{cands}

Question: does at least one candidate verify the SAME check as the official test case (same data item or behaviour, same condition, same expected outcome)? A candidate that only tests something related, broader, or a different property does not count.
Reply with JSON only: {{"covered": true|false, "best_candidate": "<candidate id or null>", "reason": "<one sentence>"}}"""

def main(plan_path, gt_path, out_path, model=None, limit=None, k=10):
    print("== coverage of the official suite, LLM judge")
    missing = [p for p in (plan_path, gt_path) if not pathlib.Path(p).exists()]
    if missing:
        print("missing input:", ", ".join(missing), "- nothing to judge"); return
    load_dotenv()
    llm = OllamaLLM(model=model or os.environ.get("TPG_EVAL_MODEL", "gemma4:31b"))
    try:
        llm.check()
    except Exception as e:
        print(f"no model available ({type(e).__name__}: {str(e)[:160]});"
              " the structural matcher is the model-free coverage figure"); return
    plan = json.load(open(plan_path)); gt = json.load(open(gt_path))
    reqs = sources(plan)
    src = lambda t: t.get("source_id") or t["requirement_id"]
    gen = plan["test_cases"]
    gt = [g for g in gt if g["clauses_18013_5"]]
    if limit: gt = gt[:limit]
    mode = os.environ.get("TPG_JUDGE_RETRIEVAL", "hybrid")
    k = int(os.environ.get("TPG_JUDGE_K", k))
    tops = top_candidates([query_text(g) for g in gt], [case_text(t, reqs) for t in gen], mode, k)
    reuse = os.environ.get("TPG_JUDGE_REUSE")
    old = {r["gt_id"]: r for r in json.load(open(reuse))} if reuse else {}
    print(f"retrieval: {mode}, {k} candidates per official case" + (f"; reusing verdicts of {reuse}" if reuse else ""))
    results = []; t0 = time.time(); reused = 0
    for n, (g, idx) in enumerate(zip(gt, tops), 1):
        top = [gen[i] for i in idx]
        was = old.get(g["id"])
        if was and was.get("covered") is not None and set(was["candidates"]) == {t["id"] for t in top}:
            results.append({**was, "reused": True}); reused += 1
            continue
        cands = "\n".join(f"- {t['id']} [{t['kind']}] (from: {reqs[src(t)]['text'][:200]})\n  objective: {t['objective']}\n  steps: {' / '.join(t['steps'])[:300]}\n  expected: {t['expected_result'][:200]}" for t in top)
        prompt = PROMPT.format(purpose=g["purpose"], scenario=g["scenario"][:800], expected=g["expected"][:600], cands=cands)
        try:
            v = llm.complete(prompt, Verdict)
            results.append({"gt_id": g["id"], "appendix": g["appendix"], "clauses": g["clauses_18013_5"], "covered": v.covered,
                            "best": v.best_candidate, "reason": v.reason, "candidates": [t["id"] for t in top]})
        except Exception as e:
            results.append({"gt_id": g["id"], "appendix": g["appendix"], "clauses": g["clauses_18013_5"], "covered": None, "error": str(e)[:200]})
        if n % 25 == 0:
            cov = sum(1 for r in results if r.get("covered")); print(f"{n}/{len(gt)} covered so far {cov} ({time.time()-t0:.0f}s)", file=sys.stderr, flush=True)
            json.dump(results, open(out_path, "w"), indent=1)
    json.dump(results, open(out_path, "w"), indent=1)
    cov = sum(1 for r in results if r.get("covered")); err = sum(1 for r in results if r.get("covered") is None)
    print(f"done: {cov}/{len(results)} covered, {err} judge errors, {reused} verdicts reused, {time.time()-t0:.0f}s")

if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], a[2], limit=int(a[3]) if len(a) > 3 else None)
