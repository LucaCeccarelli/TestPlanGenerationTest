"""Assemble the outputs from the store (spec: "Outputs", "Tailoring", "ICS method")."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .gates import traceability_errors
from .models import Clause
from .store import Store
from .techniques import coverage

_REQ = ("id", "clause_id", "name", "text", "modality", "conditions", "applies_when", "source_quote")
_ITEM = ("id", "source_id", "clause_id", "check", "kind", "group", "purpose")
_CASE = ("id", "source_id", "coverage_item_id", "kind", "objective", "preconditions", "inputs", "steps",
         "expected_result", "pass_criteria")


def _pick(record, fields) -> dict:
    d = record.model_dump()
    return {k: d[k] for k in fields}


def _pct(num: int, den: int) -> str:
    return f"{100 * num / den:.1f}%" if den else "n/a"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _json(path: Path, data) -> None:
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + \
           ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]


def _gap_source(target, behind: dict, store: Store):
    """The requirement or object a gap is about, or None (plan format: gaps point at sources)."""
    target = behind.get(target, target)
    return target if target in store.requirements or target in store.objects else None


def write_outputs(store: Store, clauses: dict[str, Clause], out_dir: str, pdf: str, model: str,
                  provider: str) -> None:
    errors = traceability_errors(store)
    if errors:
        raise ValueError("traceability errors: " + " ".join(errors[:10]))
    out = Path(out_dir)
    kept_cases = [t for t in store.test_cases.values()
                  if t.review != "rejected" and store.coverage_items[t.coverage_item_id].feasible]
    with_case = {t.coverage_item_id for t in kept_cases}
    items = [i for i in store.coverage_items.values() if i.id in with_case]
    if len(with_case) != len(kept_cases):
        raise ValueError("a coverage item has several exported test cases")
    sources = [*store.requirements.values(), *store.objects.values()]
    behind = {x.id: x.source_id for x in [*store.coverage_items.values(), *store.test_cases.values()]}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    plan = {
        "source": {"path": pdf, "generated_at": now, "model": model},
        "requirements": [_pick(r, _REQ) for r in store.requirements.values()],
        "objects": [{k: v for k, v in o.model_dump().items() if k != "role"} for o in store.objects.values()],
        "coverage_items": [_pick(i, _ITEM) for i in items],
        "test_cases": [_pick(t, _CASE) for t in kept_cases],
        "traceability": [{"source_id": s.id,
                          "coverage_item_ids": [i.id for i in items if i.source_id == s.id],
                          "test_case_ids": [t.id for t in kept_cases if t.source_id == s.id]} for s in sources],
        "gaps": [{"source_id": _gap_source(g.target, behind, store), "clause_id": g.clause_id, "stage": g.stage,
                  "reason": g.reason, "attempts": 1} for g in store.gaps],
    }
    _json(out / "output/plan.json", plan)
    _json(out / "output/model.json", {
        "feature_sets": [f.model_dump() for f in store.feature_sets.values()], "roles": store.roles,
        "excluded": store.excluded, "test_conditions": [c.model_dump() for c in store.conditions.values()],
        "coverage_items": [i.model_dump() for i in store.coverage_items.values()],
        "test_cases": [t.model_dump() for t in store.test_cases.values()]})
    by_role: dict[str, list] = defaultdict(list)
    for i in store.ics.values():
        by_role[i.role or "unspecified"].append(i.model_dump())
    _json(out / "output/ics.json", {"roles": by_role})
    _write(out / "output/report.md", _report(store, len(kept_cases), pdf, model, provider))
    _write(out / "trace/run.md", _run_record(store, pdf, model, provider, now))


def _report(store: Store, exported: int, pdf: str, model: str, provider: str) -> str:
    by_stage = Counter(g.stage for g in store.gaps)
    L = [f"# Test plan report: {Path(pdf).name}", "", f"Provider {provider}, model {model}.", "", "## Counts", ""]
    L += _table(["Measure", "Count"], [
        ["Requirements", len(store.requirements)], ["Objects", len(store.objects)], ["ICS items", len(store.ics)],
        ["Test conditions", len(store.conditions)], ["Coverage items", len(store.coverage_items)],
        ["Test cases exported", exported],
        *[[f"Gaps, stage {s}", by_stage[s]] for s in ("extract", "model", "generate")]])
    L += ["", "## Coverage", ""]
    rows = []
    planned = {c for f in store.feature_sets.values() for c in f.clause_ids}
    orphans = [i for i in store.coverage_items.values() if i.clause_id not in planned]
    for fs in [*store.feature_sets.values(), *([None] if orphans else [])]:
        groups: dict[str, list] = {t: [] for t in fs.techniques} if fs else {}
        for i in store.coverage_items.values():
            if (i.clause_id in fs.clause_ids) if fs else (i in orphans):
                cond = store.conditions.get(i.test_condition_id) if i.test_condition_id else None
                derived = "ics" if i.check in ("capability", "presence", "absence") else "attribute"
                groups.setdefault(cond.technique if cond else derived, []).append(i)
        for tech, items in groups.items():
            covered, identified, infeasible = coverage(items, list(store.test_cases.values()))
            rows.append([fs.id if fs else "(no feature set)", tech, identified, covered, infeasible,
                         _pct(covered, identified), _pct(covered, identified - infeasible),
                         fs.completion_criterion if fs else "-"])
    L += _table(["Feature set", "Technique", "Identified", "Covered", "Infeasible", "Coverage (infeasible not covered)",
                 "Coverage (infeasible discounted)", "Completion criterion (29119-4 cl. 6.1)"], rows)
    L += ["", "This is designed coverage: no test is executed, so an item counts as covered when it has a test case "
              "that was not rejected.", "", "## Gaps", ""]
    for stage in ("extract", "model", "generate"):
        gaps = [g for g in store.gaps if g.stage == stage]
        L += [f"### {stage} ({len(gaps)})", ""] + [f"- {g.target or '-'} (clause {g.clause_id}): {g.reason}"
                                                   for g in gaps] + [""]
    L += ["## Tailoring", "",
          "- TD5 (test sets) and TD6 (test procedures) of ISO/IEC/IEEE 29119-2 are not performed: the common plan "
          "format and the scoring stop at test cases.",
          "- Stakeholder approval steps are replaced by the gates.",
          "- Risk-based priority is reduced to the modality.",
          "- Coverage is designed coverage: the standard counts executed test cases, and nothing is executed.", ""]
    return "\n".join(L)


def _span(a: str | None, b: str | None) -> str:
    """b - a as H:MM:SS, or "unknown" when a time is missing (journals written before timestamps)."""
    if not a or not b:
        return "unknown"
    parse = lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    return str(parse(b) - parse(a))


def _run_record(store: Store, pdf: str, model: str, provider: str, now: str) -> str:
    ev = store.events
    sessions = [e for e in ev if e["kind"] == "session"]
    tools: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for e in ev:
        if e["kind"] == "tool":
            tools[e["name"]][0 if e["accepted"] else 1] += 1
    per_phase = Counter(e["phase"] for e in sessions)
    waited = sum(e["seconds"] for e in ev if e["kind"] == "wait")
    L = ["# Run record", "", f"- Provider: {provider}", f"- Model: {model}", f"- PDF: {pdf}",
         f"- Start (first journal entry): {store.first_ts or 'unknown'}",
         f"- End (last journal entry): {store.last_ts or 'unknown'}",
         f"- Elapsed: {_span(store.first_ts, store.last_ts)}",
         f"- Outputs written: {now}",
         f"- Restarts: {len(store.restarts)}",
         f"- Waiting after provider errors: {timedelta(seconds=waited)} "
         f"({sum(e['kind'] == 'wait' for e in ev)} waits)",
         f"- Sessions: {len(sessions)} (" + ", ".join(f"{p} {n}" for p, n in per_phase.items()) + ")",
         f"- Turns: {sum(e['turns'] for e in sessions)}",
         f"- Input tokens: {sum(e['input_tokens'] for e in sessions)}",
         f"- Output tokens: {sum(e['output_tokens'] for e in sessions)}",
         f"- Model time: {sum(e['model_seconds'] for e in sessions) / 3600:.2f} hours", "",
         "## Tool calls", ""]
    L += _table(["Tool", "Accepted", "Refused"], [[n, a, r] for n, (a, r) in sorted(tools.items())])
    L += ["", "## Time per phase", "",
          "From the start of the phase's first session to the end of its last one. A case rewritten after a "
          "rejection is a design session, so the design span can reach into the review.", ""]
    span: dict[str, list] = {}
    for e in sessions:
        s = span.setdefault(e["phase"], [e.get("started") or e.get("ts"), None])
        s[1] = e.get("ts")
    L += _table(["Phase", "Sessions", "Time"], [[p, per_phase[p], _span(a, b)] for p, (a, b) in span.items()])
    L += ["", "## Restarts", ""]
    L += [f"- {b or 'unknown'}, idle for {_span(a, b)} before it" for a, b in store.restarts] or ["None."]
    L += ["", "## Units that ended on the budget", ""]
    L += [f"- {e['phase']} {e['unit']}" for e in sessions if e["stop"] == "budget"] or ["None."]
    L += ["", "## Sessions that stopped with an error", ""]
    L += [f"- {e['phase']} {e['unit']}" + (f" at {e['ts']}" if e.get("ts") else "")
          + (f": {e['error']}" if e.get("error") else "") for e in sessions if e["stop"] == "error"] or ["None."]
    return "\n".join(L) + "\n"
