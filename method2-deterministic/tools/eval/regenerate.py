"""Run the generation stage alone on an existing plan, keeping its requirements, objects, ICS items
and coverage items as they are. For a plan whose generation failed: the earlier stages are not paid
for again, and what was already measured on them (the structural match) stays valid.

    uv run python tools/eval/regenerate.py PLAN_IN STANDARD PLAN_OUT [model]

Each source's cases and gaps are appended to PLAN_OUT.cases.jsonl as they arrive, and a rerun of the
same command resumes after the sources already there.
"""
import json, pathlib, sys
from tpg.emit import build_plan, write_plan
from tpg.generate import generate
from tpg.ingest import ingest
from tpg.llm import OllamaLLM, load_dotenv
from tpg.models import Gap, TestCase, TestPlan
from tpg.pipeline import GIVE_UP_AFTER, _append, _units


def main(plan_in, standard, plan_out, model="qwen3.8:27b"):
    load_dotenv()
    llm = OllamaLLM(model=model); llm.check()
    plan = TestPlan.model_validate_json(pathlib.Path(plan_in).read_text())
    clauses = ingest(standard)
    journal = pathlib.Path(plan_out + ".cases.jsonl")
    cases, gaps = [], []
    for line in journal.read_text().splitlines() if journal.exists() else []:
        (kind, obj), = json.loads(line).items()
        (cases if kind == "test_case" else gaps).append((TestCase if kind == "test_case" else Gap).model_validate(obj))
    done = {x.source_id for x in cases + gaps}
    units = [u for u in _units(plan.coverage_items, True) if u[0].source_id not in done]
    print(f"{len(done)} sources already in the journal, {len(units)} to generate", file=sys.stderr, flush=True)
    for n, unit in enumerate(units, 1):
        got, unit_gaps = generate(unit, plan.requirements, plan.objects, clauses, llm,
                                  log=lambda s: print(s, file=sys.stderr, flush=True))
        cases += got; gaps += unit_gaps
        _append(str(journal), [("test_case", c) for c in got] + [("gap", g) for g in unit_gaps])
        if not cases and n >= GIVE_UP_AFTER:
            sys.exit(f"no test case for the first {n} sources; last gap: {gaps[-1].reason}")
    source = plan.source.model_copy(update={"model": model})
    out = build_plan(source, plan.requirements, plan.objects, plan.ics, plan.coverage_items, cases,
                     [g for g in plan.gaps if g.stage != "generate"] + gaps)
    write_plan(out, plan_out)
    print(f"wrote {plan_out}: {len(cases)} test cases, {len(gaps)} generation gaps", file=sys.stderr)


if __name__ == "__main__":
    main(*sys.argv[1:5])
