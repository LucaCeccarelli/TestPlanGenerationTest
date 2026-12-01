import json

import pytest

from planharness.assemble import write_outputs
from planharness.ingest import ingest
from planharness.models import CoverageItem, FeatureSet, TestCase
from planharness.providers.scripted import ScriptedProvider
from planharness.runner import run
from planharness.store import Store
from tests.test_runner import good

PLAN_KEYS = {"source", "requirements", "objects", "coverage_items", "test_cases", "traceability", "gaps"}
CASE_KEYS = {"id", "source_id", "coverage_item_id", "kind", "objective", "preconditions", "inputs", "steps",
             "expected_result", "pass_criteria"}


def build(tmp_path, pdf, mutate=None):
    store = run(pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), log=lambda s: None)
    if mutate:
        mutate(store)
    clauses = {c.id: c for c in ingest(pdf)}
    write_outputs(store, clauses, str(tmp_path), pdf, "m-1", "scripted")
    return store


@pytest.fixture
def out(tmp_path, sample_pdf):
    build(tmp_path, sample_pdf)
    return tmp_path


def load(out, name):
    return json.loads((out / name).read_text(encoding="utf-8"))


def test_plan_follows_the_common_format(out):
    p = load(out, "output/plan.json")
    assert set(p) == PLAN_KEYS
    assert set(p["source"]) == {"path", "generated_at", "model"} and p["source"]["generated_at"].endswith("Z")
    assert set(p["test_cases"][0]) == CASE_KEYS
    assert "role" not in p["requirements"][0] and "role" not in p["objects"][0]
    assert set(p["coverage_items"][0]) == {"id", "source_id", "clause_id", "check", "kind", "group", "purpose"}
    ids = {x["id"] for x in p["requirements"] + p["objects"]}
    assert all(c["source_id"] in ids for c in p["coverage_items"])
    assert {t["source_id"] for t in p["traceability"]} == ids


def test_one_case_per_coverage_item(out):
    p = load(out, "output/plan.json")
    assert p["coverage_items"] and sorted(c["id"] for c in p["coverage_items"]) == sorted(
        t["coverage_item_id"] for t in p["test_cases"])
    entry = next(t for t in p["traceability"] if t["coverage_item_ids"])
    assert entry["test_case_ids"] and len(entry["test_case_ids"]) == len(entry["coverage_item_ids"])


def test_ics_is_grouped_by_role(out):
    m = load(out, "output/model.json")
    assert set(m) == {"feature_sets", "roles", "excluded", "test_conditions", "coverage_items", "test_cases"}
    assert set(m["roles"]) == {"reader", "device"} and "ics_selection" in m["test_cases"][0]


def test_ics_items_land_under_their_role(tmp_path, sample_pdf):
    from planharness.models import ICSItem

    def add(store):
        src = next(iter(store.requirements))
        for n, role in enumerate(("reader", None), 1):
            store.add(ICSItem(id=f"ICS-000{n}", source_id=src, role=role, feature="f", kind="support", status="o",
                              group=None, condition=None, depends_on=None))

    build(tmp_path, sample_pdf, add)
    roles = load(tmp_path, "output/ics.json")["roles"]
    assert [i["id"] for i in roles["reader"]] == ["ICS-0001"] and [i["id"] for i in roles["unspecified"]] == ["ICS-0002"]


def test_report_gives_coverage_per_technique(out):
    r = (out / "output/report.md").read_text(encoding="utf-8")
    assert r.index("Counts") < r.index("Coverage") < r.index("Gaps") < r.index("Tailoring")
    assert "sample.pdf" in r and "scripted" in r and "m-1" in r
    # 2.1: requirement (2 items, both covered) and boundary_value_analysis (4 items) share a feature set
    assert "| FS-0001 | requirement | 2 | 2 | 0 | 100.0% | 100.0% |" in r
    assert "| FS-0001 | boundary_value_analysis | 4 | 4 | 0 | 100.0% | 100.0% |" in r
    assert "every item has a case" in r and "designed coverage" in r
    for s in ("TD5", "TD6", "approval"):
        assert s in r


def test_run_record_counts_refused_calls(tmp_path, sample_pdf):
    def refuse(store):
        store.event("tool", name="record_requirement", accepted=False)

    build(tmp_path, sample_pdf, refuse)
    r = (tmp_path / "trace/run.md").read_text(encoding="utf-8")
    assert "scripted" in r and "m-1" in r and "sample.pdf" in r
    line = next(l for l in r.splitlines() if l.startswith("| record_requirement |"))
    accepted, refused = (c.strip() for c in line.split("|")[2:4])
    assert int(accepted) >= 1 and refused == "1"
    assert "Restarts: 0" in r


def test_run_record_lists_units_over_budget(tmp_path, sample_pdf):
    build(tmp_path, sample_pdf, lambda s: s.event(
        "session", phase="analyse", unit="2.1", stop="budget", turns=30, input_tokens=1, output_tokens=2,
        model_seconds=3600.0))
    r = (tmp_path / "trace/run.md").read_text(encoding="utf-8")
    assert "analyse 2.1" in r


def test_run_record_gives_wall_times_restarts_and_errors(tmp_path):
    def ev(ts, kind, **kw):
        return json.dumps({"type": "event", "kind": kind, **kw, **({"ts": ts} if ts else {})})

    def ses(ts, phase, stop="finished", started=None, **kw):
        return ev(ts, "session", phase=phase, unit="u", stop=stop, turns=1, input_tokens=0, output_tokens=0,
                  model_seconds=0.0, **({"started": started} if started else {}), **kw)

    journal = tmp_path / "work" / "journal.jsonl"
    journal.parent.mkdir()
    journal.write_text("\n".join([
        ev(None, "role", name="r", description="d"),  # an entry from before timestamps
        ses("2026-12-01T10:00:00Z", "plan", started="2026-12-01T09:00:00Z"),
        ses("2026-12-01T10:30:00Z", "analyse", started="2026-12-01T10:00:00Z"),
        ses("2026-12-01T11:00:00Z", "analyse", stop="error", started="2026-12-01T11:00:00Z", error="ollama: down"),
        ev("2026-12-01T11:00:00Z", "wait", phase="analyse", unit="u", seconds=30),
        ev("2026-12-01T13:00:00Z", "restart"),
        ses("2026-12-01T14:00:00Z", "analyse", started="2026-12-01T13:00:00Z"),
    ]) + "\n")
    store = Store.open(str(journal))
    write_outputs(store, {}, str(tmp_path), "x.pdf", "m", "scripted")
    r = (tmp_path / "trace/run.md").read_text(encoding="utf-8")
    for line in ("- Start (first journal entry): 2026-12-01T10:00:00Z", "- End (last journal entry): 2026-12-01T14:00:00Z",
                 "- Elapsed: 4:00:00", "- Restarts: 1", "- Waiting after provider errors: 0:00:30 (1 waits)",
                 "| plan | 1 | 1:00:00 |", "| analyse | 3 | 4:00:00 |",
                 "- 2026-12-01T13:00:00Z, idle for 2:00:00 before it",
                 "- analyse u at 2026-12-01T11:00:00Z: ollama: down", "- Outputs written: "):
        assert line in r, line


def test_traceability_error_fails_loudly(tmp_path, sample_pdf):
    def dangle(store):
        store.add(CoverageItem(id="CI-9999", source_id="R-9999", clause_id="2.1", test_condition_id=None,
                               ics_item_id=None, purpose="p", priority="low", check="nominal", kind="nominal",
                               group="valid_behaviour", feasible=True, infeasible_reason=None))

    with pytest.raises(ValueError, match="R-9999"):
        build(tmp_path, sample_pdf, dangle)
    assert not (tmp_path / "output").exists()


def test_rejected_case_is_absent_but_its_gap_is_there(tmp_path, sample_pdf):
    from planharness.models import Gap

    def reject(store):
        t = next(iter(store.test_cases.values()))
        store.test_cases[t.id] = t.model_copy(update={"review": "rejected", "rejections": 2, "defect": "d"})
        store.add(Gap(target=t.coverage_item_id, clause_id="2.1", stage="generate", reason="rejected twice: d"))
        reject.ids = (t.id, t.coverage_item_id, store.coverage_items[t.coverage_item_id].source_id)

    build(tmp_path, sample_pdf, reject)
    tc, ci, src = reject.ids
    p = load(tmp_path, "output/plan.json")
    assert tc not in [t["id"] for t in p["test_cases"]] and ci not in [c["id"] for c in p["coverage_items"]]
    assert p["gaps"] == [{"source_id": src, "clause_id": "2.1", "stage": "generate",
                          "reason": "rejected twice: d", "attempts": 1}]
    assert all(ci not in t["coverage_item_ids"] for t in p["traceability"])


def test_percentages_are_na_without_items(tmp_path, sample_pdf):
    def empty(store):
        store.add(FeatureSet(id="FS-0099", objective="o", priority="low", techniques=["scenario"],
                             completion_criterion="crit", clause_ids=["9"]))

    build(tmp_path, sample_pdf, empty)
    r = (tmp_path / "output/report.md").read_text(encoding="utf-8")
    assert "| FS-0099 | scenario | 0 | 0 | 0 | n/a | n/a | crit |" in r


def test_infeasible_and_rejected_items_in_the_report_and_the_plan_invariant(tmp_path, sample_pdf):
    from planharness.models import Gap
    ids = {}

    def mutate(store):
        bva = [i for i in store.coverage_items.values() if i.check.startswith("boundary")]
        a, b = bva[0], bva[1]
        store.coverage_items[a.id] = a.model_copy(update={"feasible": False, "infeasible_reason": "r"})  # has a case
        t = next(t for t in store.test_cases.values() if t.coverage_item_id == b.id)
        store.test_cases[t.id] = t.model_copy(update={"review": "rejected", "rejections": 2})
        store.add(Gap(target="R-9999", clause_id="2.1", stage="model", reason="unknown target"))
        ids["a"], ids["b"] = a.id, b.id

    build(tmp_path, sample_pdf, mutate)
    r = (tmp_path / "output/report.md").read_text(encoding="utf-8")
    # 4 identified, 2 covered, 1 infeasible: 2/4 = 50.0% and 2/3 = 66.7%
    assert "| FS-0001 | boundary_value_analysis | 4 | 2 | 1 | 50.0% | 66.7% |" in r
    p = load(tmp_path, "output/plan.json")
    items = {c["id"] for c in p["coverage_items"]}
    assert ids["a"] not in items and ids["b"] not in items
    cases = p["test_cases"]
    assert sorted(t["coverage_item_id"] for t in cases) == sorted(items)
    src = {x["id"] for x in p["requirements"] + p["objects"]}
    ref = [c["source_id"] for c in p["coverage_items"] + cases + p["traceability"]]
    assert set(ref) <= src and all(g["source_id"] is None or g["source_id"] in src for g in p["gaps"])
    assert [g["source_id"] for g in p["gaps"]] == [None]


def test_items_of_unplanned_clauses_are_reported(tmp_path, sample_pdf):
    def drop(store):
        store.feature_sets.clear()

    build(tmp_path, sample_pdf, drop)
    r = (tmp_path / "output/report.md").read_text(encoding="utf-8")
    assert "| (no feature set) | requirement |" in r and "| (no feature set) | boundary_value_analysis | 4 | 4 | 0 | 100.0% | 100.0% | - |" in r
