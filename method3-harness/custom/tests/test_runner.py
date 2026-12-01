import json
import re

import pytest

from planharness.gates import open_items
from planharness.prompts import PARAMETER_SHAPES, packet, system_prompt
from planharness.providers import ProviderError
from planharness.providers.scripted import ScriptedProvider
from planharness.runner import MAX_SESSIONS, run
from planharness.store import Store
from planharness.techniques import parameter_errors

S21 = ["The reader shall send a request.", "The request may carry a nonce of 8 to 64 bytes."]
S22 = "The device shall answer within 5 seconds."


def agent_of(system):
    return re.match(r"You are the (\w+)\.", system)[1]


def last_id(journal, prefix):
    s = Store.open(journal)
    return max(i for d in (s.requirements, s.objects) for i in d if i.startswith(prefix + "-"))


def req(name, quote, modality, role):
    return ("record_requirement", dict(name=name, text=quote, modality=modality, conditions=[], applies_when=[],
                                       source_quote=quote, role=role, direction="received"))


def obj(name, quote, presence):
    return ("record_object", dict(name=name, kind="field", direction="produced", presence=presence, condition=None,
                                  type=None, value_domain=None, size=None, relations=[], applies_when=[],
                                  source_quote=quote, origin="prose", role="device"))


def cond(source_id, technique="requirement", parameters=None):
    return ("record_test_condition", dict(source_id=source_id, description="d", priority="high", technique=technique,
                                          parameters=parameters or {}))


def good_planner(packet):
    listed = set(re.findall(r"^(\S+) \| ", packet, re.M))
    yield "declare_role", dict(name="reader", description="sends requests")
    yield "declare_role", dict(name="device", description="answers")
    for ids, tech in ((["2.1"], ["requirement", "boundary_value_analysis"]), (["2.2", "A.1"], ["requirement"])):
        ids = [i for i in ids if i in listed]
        if ids:
            yield "define_feature_set", dict(objective="o", priority="high", techniques=tech,
                                             completion_criterion="every item has a case", clause_ids=ids)
    yield "finish_unit", {}


def good_analyst(journal, packet):
    unit = re.search(r"^Unit: clause (\S+)", packet, re.M)[1]
    if unit == "2.1":
        yield req("send", S21[0], "shall", "reader")
        yield cond(last_id(journal, "R"))
        yield req("nonce", S21[1], "may", "reader")
        yield cond(last_id(journal, "R"), "boundary_value_analysis", {"min": "8 bytes", "max": "64 bytes"})
    elif unit == "2.2":
        yield req("answer", S22, "shall", "device")
        yield cond(last_id(journal, "R"))
        yield obj("status", "Field status is mandatory.", "mandatory")
        yield obj("detail", "Field detail is optional.", "optional")
    yield "finish_unit", {}


def good_designer(packet):
    for ci in re.findall(r"^- (CI-\d+) \|.*\| (?:no test case yet|rejected:)", packet, re.M):
        yield "write_test_case", dict(coverage_item_id=ci, objective="o", preconditions=[], inputs=[],
                                      steps=["Send the request."], expected_result="The answer arrives.",
                                      pass_criteria="pass if it arrives")
    yield "finish_unit", {}


def pending(packet):
    return re.findall(r"^Case (TC-\d+) \(pending\)", packet, re.M)


def good_reviewer(packet):
    for tc in pending(packet):
        yield "accept_case", dict(test_case_id=tc)
    yield "finish_unit", {}


def good(tmp_path, **override):
    journal = str(tmp_path / "work" / "journal.jsonl")
    agents = {"planner": good_planner, "analyst": lambda p: good_analyst(journal, p), "designer": good_designer,
              "reviewer": good_reviewer, **override}
    return lambda system, packet, tools: agents[agent_of(system)](packet)


def sessions(store, phase=None):
    return [e for e in store.events if e["kind"] == "session" and phase in (None, e["phase"])]


def counts(store):
    return [len(d) for d in (store.requirements, store.objects, store.conditions, store.coverage_items,
                             store.test_cases, store.ics, store.gaps)]


def test_end_to_end_on_the_fixture(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), log=lambda s: None)
    assert store.done("review") and store.gaps == []
    assert all(any(t.coverage_item_id == c.id for t in store.test_cases.values()) for c in store.coverage_items.values())
    assert all(store.done(p) for p in ("plan", "analyse", "design", "review"))
    assert {s.clause_id for s in [*store.requirements.values(), *store.objects.values()]} == {"2.1", "2.2"}
    assert [e["unit"] for e in sessions(store, "analyse")] == ["2.1", "2.2"]  # the informative annex is not analysed
    assert any(t.review == "accepted" for t in store.test_cases.values())
    s = sessions(store)[0]
    assert set(s) >= {"phase", "unit", "stop", "turns", "input_tokens", "output_tokens", "model_seconds"}
    assert Store.open(str(tmp_path / "work" / "journal.jsonl")).events == store.events  # all on disk


def test_resume_does_not_redo(tmp_path, sample_pdf):
    full = run(sample_pdf, str(tmp_path / "a"), ScriptedProvider(good(tmp_path / "a")), log=lambda s: None)
    out = tmp_path / "b"

    def outage(packet):
        raise ProviderError("down")

    with pytest.raises(ProviderError):
        run(sample_pdf, str(out), ScriptedProvider(good(out, designer=outage)), log=lambda s: None)
    first = Store.open(str(out / "work" / "journal.jsonl"))
    assert first.done("analyse") and not first.done("design")
    store = run(sample_pdf, str(out), ScriptedProvider(good(out)), log=lambda s: None)
    assert [e["kind"] for e in store.events].count("restart") == 1
    assert len({r.source_quote for r in store.requirements.values()}) == len(store.requirements) == 3
    assert len(sessions(store, "analyse")) == 2
    assert counts(store) == counts(full) and store.done("review")


def test_provider_error_is_retried_then_stops_the_run_and_makes_no_gap(tmp_path, sample_pdf, waits):
    def down(packet):
        raise ProviderError("down")

    with pytest.raises(ProviderError):
        run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, analyst=down)), log=lambda s: None)
    store = Store.open(str(tmp_path / "work" / "journal.jsonl"))
    assert store.gaps == [] and store.done("plan") and len(store.feature_sets) == 2
    assert not store.done("analyse", "2.1")
    assert waits == [30, 60, 120, 240, 480]
    assert [(e["unit"], e["stop"], e["turns"], e["input_tokens"]) for e in sessions(store, "analyse")] == \
        [("2.1", "error", 0, 0)] * 6
    assert [e["seconds"] for e in store.events if e["kind"] == "wait"] == [30, 60, 120, 240, 480]


def test_one_provider_error_is_retried_and_not_counted(tmp_path, sample_pdf, waits):
    failed = []

    def once_then_note(packet):  # the first session fails; then the unit makes progress every session
        if not failed:
            failed.append(1)
            raise ProviderError("down")
        yield "record_gap", dict(target=None, reason="a note that quotes nothing")
        yield "finish_unit", {}

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, analyst=once_then_note)),
                log=lambda s: None)
    assert waits == [30] and store.done("review")
    s21 = [e["stop"] for e in sessions(store, "analyse") if e["unit"] == "2.1"]
    assert s21 == ["error"] + ["budget"] * MAX_SESSIONS  # the error session does not count against the unit


def test_unit_out_of_budget_becomes_gaps(tmp_path, sample_pdf):
    def idle(packet):
        yield "read_clause", dict(clause_id="2.1")
        yield "finish_unit", {}

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, analyst=idle)), log=lambda s: None)
    assert [e["unit"] for e in sessions(store, "analyse")] == ["2.1", "2.2"]  # one session each: no progress
    gaps = [g for g in store.gaps if g.clause_id == "2.1"]
    assert [(g.target, g.stage) for g in gaps] == [(None, "extract")] * 2
    assert all(any(s in g.reason for g in gaps) for s in S21)
    clauses = {"2.1": _clause("2.1", S21)}
    assert open_items(store, clauses, "analyse", "2.1") == [] and store.done("review")


def _clause(id, sentences):
    from planharness.models import Clause
    return Clause(id=id, title="t", text=" ".join(sentences), normative=True, sentences=sentences)


def test_unplanned_clause_becomes_gap_and_is_excluded(tmp_path, sample_pdf):
    def lazy(packet):
        yield "finish_unit", {}

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, planner=lazy)), log=lambda s: None)
    assert sorted(store.excluded) == ["2.1", "2.2"]
    assert sorted((g.clause_id, g.stage, g.target) for g in store.gaps) == [("2.1", "extract", None),
                                                                             ("2.2", "extract", None)]
    assert len(sessions(store, "plan")) == 1 and sessions(store, "analyse") == []


def test_continuation_only_on_progress(tmp_path, sample_pdf):
    def one_note(packet):
        yield "record_gap", dict(target=None, reason="a note that quotes nothing")
        yield "finish_unit", {}

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, analyst=one_note)), log=lambda s: None)
    assert [e["unit"] for e in sessions(store, "analyse")] == ["2.1"] * MAX_SESSIONS + ["2.2"] * MAX_SESSIONS
    assert store.done("analyse", "2.1")


def test_rejected_case_is_rewritten_once_then_gapped(tmp_path, sample_pdf):
    seen = []

    def designer(packet):
        seen.append(packet)
        return good_designer(packet)

    def picky(packet):
        cases = pending(packet)
        if cases:
            yield "reject_case", dict(test_case_id=cases[0], defect="the expected result is vague")
        for tc in cases[1:]:
            yield "accept_case", dict(test_case_id=tc)
        yield "finish_unit", {}

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, designer=designer, reviewer=picky)),
                log=lambda s: None)
    twice = [t for t in store.test_cases.values() if t.rejections == 2]
    assert len(twice) == 2  # the first sampled case of each feature set
    for t in twice:
        assert t.review == "rejected"
        gap = [g for g in store.gaps if g.target == t.coverage_item_id]
        assert len(gap) == 1 and gap[0].stage == "generate" and gap[0].reason.startswith("rejected twice: ")
    rewrites = [p for p in seen if "the expected result is vague" in p]
    assert len(rewrites) == 2  # one designer session per rejected case, showing the defect
    assert store.done("review")


def test_clause_without_normative_sentence_runs_no_session(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), log=lambda s: None)
    units = {e["unit"] for e in sessions(store)}
    assert not units & {"1", "2", "A", "A.1"}


def test_clause_filter(tmp_path, sample_pdf):
    packets = []

    def planner(packet):
        packets.append(packet)
        return good_planner(packet)

    def analyst(packet):  # the tools see the whole document, not only the selection
        yield "read_clause", dict(clause_id="2.2")
        yield "search_standard", dict(text="device shall answer")
        yield from good_analyst(str(tmp_path / "work" / "journal.jsonl"), packet)

    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, planner=planner, analyst=analyst)),
                clause_ids=["2.1"], log=lambda s: None)
    assert [e["unit"] for e in sessions(store, "analyse")] == ["2.1"]
    assert re.findall(r"^(\S+) \| ", packets[0], re.M) == ["2.1"]
    assert store.done("review") and store.gaps == []
    reads = [e for e in store.events if e["kind"] == "tool" and e["name"] in ("read_clause", "search_standard")]
    assert len(reads) == 2 and all(e["accepted"] for e in reads)


def test_select_takes_sub_clauses():
    from planharness.models import Clause
    from planharness.runner import select
    doc = [Clause(id=i, title="t", text="x", normative=True, sentences=[]) for i in ("2", "2.1", "2.10", "20", "3")]
    assert list(select(doc, ["2"])) == ["2", "2.1", "2.10"]
    assert list(select(doc, ["2.1", "3"])) == ["2.1", "3"]
    assert list(select(doc, None)) == ["2", "2.1", "2.10", "20", "3"] and select(doc, ["9"]) == {}


def test_plan_log_counts_planned_and_excluded(tmp_path, sample_pdf):
    def one_set(packet):
        yield "declare_role", dict(name="reader", description="sends requests")
        yield "define_feature_set", dict(objective="o", priority="high", techniques=["requirement"],
                                         completion_criterion="c", clause_ids=["2.1"])
        yield "finish_unit", {}

    lines = []
    run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, planner=one_set)), log=lines.append)
    assert ("plan: 1 clauses planned in 1 feature sets; 0 excluded by the planner, 1 excluded by the harness "
            "(not assigned)") in lines


def test_trace_keeps_every_provider_event(tmp_path, sample_pdf):
    long = "x" * 3000

    def planner(packet):
        yield "record_gap", dict(target=None, reason=long)
        yield from good_planner(packet)

    run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, planner=planner)), log=lambda s: None)
    events = [json.loads(x) for x in (tmp_path / "trace" / "events.jsonl").read_text().splitlines()]
    assert all(set(e) == {"ts", "phase", "unit", "kind", "name", "data"} for e in events)
    first = events[0]
    assert (first["phase"], first["unit"], first["kind"], first["name"]) == ("plan", "outline", "tool_call", "record_gap")
    assert first["data"]["reason"] == long  # tool-call arguments in full
    assert {e["phase"] for e in events} == {"plan", "analyse", "design", "review"}
    assert all(len(e["data"]) <= 2000 for e in events if e["kind"] == "tool_result")


def test_session_killed_after_recording_resumes_without_duplicates(tmp_path, sample_pdf, waits):
    full = run(sample_pdf, str(tmp_path / "a"), ScriptedProvider(good(tmp_path / "a")), log=lambda s: None)
    out = tmp_path / "b"

    def killed(packet):  # records the first requirement of 2.1, then the provider fails, on every retry too
        yield req("send", S21[0], "shall", "reader")
        raise ProviderError("down")

    with pytest.raises(ProviderError):
        run(sample_pdf, str(out), ScriptedProvider(good(out, analyst=killed)), log=lambda s: None)
    first = Store.open(str(out / "work" / "journal.jsonl"))
    assert len(first.requirements) == 1 and len(waits) == 5
    refused = [e for e in first.events if e["kind"] == "tool" and e["name"] == "record_requirement"]
    assert [e["accepted"] for e in refused] == [True] + [False] * 5  # each retry's re-record is refused
    store = run(sample_pdf, str(out), ScriptedProvider(good(out)), log=lambda s: None)
    assert store.done("review") and counts(store) == counts(full)
    assert len({(r.clause_id, r.source_quote) for r in store.requirements.values()}) == len(store.requirements)


def test_reviewer_provider_is_used(tmp_path, sample_pdf):
    called = []

    def reviewer(system, packet, tools):
        called.append(agent_of(system))
        return good_reviewer(packet)

    run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), reviewer=ScriptedProvider(reviewer),
        log=lambda s: None)
    assert called and set(called) == {"reviewer"}


def test_system_prompt_is_stable():
    assert system_prompt("analyst") == system_prompt("analyst") and "verbatim" in system_prompt("analyst")
    for agent in ("planner", "analyst", "designer", "reviewer"):
        assert system_prompt(agent).startswith(f"You are the {agent}.") and "finish_unit" in system_prompt(agent)


def test_parameter_shapes_are_accepted():
    for technique, shape in PARAMETER_SHAPES.items():
        assert parameter_errors(technique, shape) == [], technique


def test_analyst_packet(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), log=lambda s: None)
    from planharness.ingest import ingest
    clauses = {c.id: c for c in ingest(sample_pdf)}
    p = packet("analyst", store, clauses, "2.1")
    assert f"1. {S21[0]}" in p and f"2. {S21[1]}" in p
    assert "boundary_value_analysis" in p and "reader" in p and "R-0001" in p
    assert p.count(clauses["2.1"].text) == 1


def test_role_and_ics_value_prompts(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path)), log=lambda s: None)
    from planharness.ingest import ingest
    clauses = {c.id: c for c in ingest(sample_pdf)}
    assert "Declared roles: reader (sends requests); device (answers)" in packet("analyst", store, clauses, "2.1")
    assert "give the role on every requirement and every object" in system_prompt("analyst")
    assert "the value declared by the supplier in ICS item <id>" in system_prompt("designer")
    p = packet("designer", store, clauses, "R-0002#1")  # the "may" requirement: one support ICS item
    item = next(i for i in store.ics.values() if i.source_id == "R-0002")
    assert f"- {item.id} | support | o | {item.feature} | - | -" in p


def _fs(packet):
    return re.search(r"review of feature set (FS-\d+)", packet)[1]


def late_rejector(out):
    """First session of a set: reject its first case. Second: judge nothing. After the rewrite: reject every pending
    case, so the other sampled cases are rejected for the first time in the last review session. The session number
    is read from the journal, so a rerun behaves the same."""
    def reviewer(packet):
        n = 1 + len([e for e in sessions(Store.open(str(out / "work" / "journal.jsonl")), "review")
                     if e["unit"] == _fs(packet)])
        cases = pending(packet)
        for tc in cases[:1] if n == 1 else cases if n == 3 else []:
            yield "reject_case", dict(test_case_id=tc, defect="the expected result is vague")
        yield "read_clause", dict(clause_id="2.1")
        yield "finish_unit", {}
    return reviewer


def test_case_first_rejected_after_the_rewrite_becomes_a_gap(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good(tmp_path, reviewer=late_rejector(tmp_path))),
                log=lambda s: None)
    once = [t for t in store.test_cases.values() if t.review == "rejected" and t.rejections == 1]
    assert len(once) == 4  # two per feature set
    for t in [t for t in store.test_cases.values() if t.review == "rejected"]:
        gap = [g for g in store.gaps if g.target == t.coverage_item_id]
        assert len(gap) == 1 and gap[0].stage == "generate"
        assert gap[0].reason == ("rejected twice: " if t.rejections == 2 else "rejected: ") + t.defect


def _gaps(store):
    return sorted((g.target, g.clause_id, g.stage, g.reason) for g in store.gaps)


def test_resume_after_a_crash_in_the_rewrite_session(tmp_path, sample_pdf):
    full = run(sample_pdf, str(tmp_path / "a"), ScriptedProvider(good(tmp_path / "a", reviewer=late_rejector(tmp_path / "a"))),
               log=lambda s: None)
    out, down, crashed = tmp_path / "b", [True], []

    def flaky(packet):  # down for the whole first run, so the retries are exhausted
        if "rejected:" in packet and down[0]:
            crashed.append(1)
            raise ProviderError("down")
        return good_designer(packet)

    with pytest.raises(ProviderError):
        run(sample_pdf, str(out), ScriptedProvider(good(out, designer=flaky, reviewer=late_rejector(out))),
            log=lambda s: None)
    down[0] = False
    store = run(sample_pdf, str(out), ScriptedProvider(good(out, designer=flaky, reviewer=late_rejector(out))),
                log=lambda s: None)
    assert crashed and store.done("review")
    assert counts(store) == counts(full) and _gaps(store) == _gaps(full)
    assert len({g.target for g in store.gaps}) == len(store.gaps)


@pytest.mark.parametrize("phase, unit, override", [
    ("analyse", "2.1", dict(analyst=lambda p: iter([("finish_unit", {})]))),
    ("review", "FS-0002", dict(reviewer=None)),
])
def test_resume_after_a_crash_before_unit_done(tmp_path, sample_pdf, phase, unit, override):
    make = lambda d: good(d, **{k: v or late_rejector(d) for k, v in override.items()})  # noqa: E731
    full = run(sample_pdf, str(tmp_path / "a"), ScriptedProvider(make(tmp_path / "a")), log=lambda s: None)
    out = tmp_path / "b"
    run(sample_pdf, str(out), ScriptedProvider(make(out)), log=lambda s: None)
    journal = out / "work" / "journal.jsonl"
    lines = journal.read_text().splitlines(keepends=True)
    cut = next(n for n, l in enumerate(lines) if '"unit_done"' in l and f'"phase": "{phase}"' in l
               and f'"unit": "{unit}"' in l)
    journal.write_text("".join(lines[:cut]))  # the crash came after the unit's last session, before unit_done
    store = run(sample_pdf, str(out), ScriptedProvider(make(out)), log=lambda s: None)
    assert store.gaps and counts(store) == counts(full) and _gaps(store) == _gaps(full)
    assert len(sessions(store, phase)) == len(sessions(full, phase))  # nothing reran


def test_parallel_units_give_the_same_plan(tmp_path, sample_pdf):
    def by_name(journal, name):
        s = Store.open(journal)
        return next(r.id for r in s.requirements.values() if r.name == name)

    def analyst(journal):  # like good_analyst, but it finds its own records while another unit writes
        def script(packet):
            unit = re.search(r"^Unit: clause (\S+)", packet, re.M)[1]
            if unit == "2.1":
                yield req("send", S21[0], "shall", "reader")
                yield cond(by_name(journal, "send"))
                yield req("nonce", S21[1], "may", "reader")
                yield cond(by_name(journal, "nonce"), "boundary_value_analysis", {"min": "8 bytes", "max": "64 bytes"})
            else:
                yield req("answer", S22, "shall", "device")
                yield cond(by_name(journal, "answer"))
                yield obj("status", "Field status is mandatory.", "mandatory")
                yield obj("detail", "Field detail is optional.", "optional")
            yield "finish_unit", {}
        return script

    def go(out, parallel):
        journal = str(out / "work" / "journal.jsonl")
        return run(sample_pdf, str(out), ScriptedProvider(good(out, analyst=analyst(journal))), log=lambda s: None,
                   parallel=parallel)

    one, four = go(tmp_path / "one", 1), go(tmp_path / "four", 4)
    assert counts(four) == counts(one) and four.done("review") and four.gaps == []
    assert len(set(four.test_cases)) == len(four.coverage_items)  # no id was given twice
    assert sorted(i.purpose for i in four.coverage_items.values()) == sorted(i.purpose for i in one.coverage_items.values())
