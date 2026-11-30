"""Export a generated test plan to the flat JSON the common evaluation reads.

The three methods of the article are scored by the same judge, which needs, for every test
case, its text and the text of the requirement it was written from. This script only reshapes
what Axis B wrote; it adds nothing and calls no model.

    python scripts/export_for_eval.py PLAN.json CHUNKS.jsonl OUT.json

One requirement is written per source chunk (its text is the chunk text), and one test case per
generated case. The plan's own test case identifiers are not unique, so a case is identified by
its chunk. Fields the plan does not have (kind, pass criteria) are left at a neutral value.
"""
from __future__ import annotations

import json
import sys


def export(plan: dict, chunks: dict[str, dict]) -> dict:
    requirements: dict[str, dict] = {}
    test_cases: list[dict] = []
    for feature_set in plan["feature_sets"]:
        for condition in feature_set["test_conditions"]:
            for case in condition["test_cases"]:
                chunk_id = case["traceability"].split()[0]
                chunk = chunks[chunk_id]
                text = " ".join(chunk["text"].split())
                requirements[chunk_id] = {
                    "id": chunk_id, "clause_id": chunk.get("section", ""), "text": text,
                    "modality": case["requirement_type"].lower(), "source_quote": text[:300],
                }
                test_cases.append({
                    "id": f"TC-{chunk_id}", "source_id": chunk_id, "kind": "nominal",
                    "objective": case["objective"], "preconditions": case["preconditions"], "inputs": [],
                    "steps": [i["action"] for i in case["inputs"]],
                    "expected_result": " ".join(i["expected_result"] for i in case["inputs"]),
                    "pass_criteria": "",
                })
    return {"source": {"path": plan.get("norm_reference", ""), "model": ""},
            "requirements": list(requirements.values()), "objects": [], "coverage_items": [],
            "test_cases": test_cases, "gaps": []}


def main(plan_path: str, chunks_path: str, out_path: str) -> None:
    with open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    with open(chunks_path, encoding="utf-8") as f:
        chunks = {c["chunk_id"]: c for c in map(json.loads, f) if c}
    out = export(plan, chunks)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"{len(out['test_cases'])} test cases, {len(out['requirements'])} requirements -> {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
