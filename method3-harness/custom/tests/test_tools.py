import pytest

from planharness.models import Clause, CoverageItem, FeatureSet, TestCase
from planharness.store import Store
from planharness.tools import tools_for

TEXT = "The reader shall send a request.  The request may carry a\nnonce of 8 to 64 bytes. Field detail is optional."
CLAUSE = Clause(id="2.1", title="Request", text=TEXT, normative=True,
                sentences=["The reader shall send a request.", "The request may carry a nonce of 8 to 64 bytes.",
                           "Field detail is optional."])
OTHER = Clause(id="2.2", title="Other", text="Line one.\nThe device shall wait.", normative=True,
               sentences=["Line one.", "The device shall wait."])
CLAUSES = {"2.1": CLAUSE, "2.2": OTHER}
REQ_ARGS = {"name": "send", "text": "The reader shall send a request.", "modality": "shall", "conditions": [],
            "applies_when": [], "source_quote": "The reader shall send a request.", "role": None,
            "direction": "received"}
OBJECT_ARGS = {"name": "detail", "kind": "field", "direction": "received", "presence": "mandatory",
               "condition": None, "type": None, "value_domain": None, "size": None, "relations": [],
               "applies_when": [], "source_quote": "Field detail is optional.", "origin": "text", "role": None}
CASE_ARGS = {"coverage_item_id": "CI-0001", "objective": "o", "preconditions": [], "inputs": [],
             "steps": ["send it"], "expected_result": "accepted", "pass_criteria": "status ok"}


@pytest.fixture
def store(tmp_path):
    return Store.open(str(tmp_path / "j.jsonl"))


def call(tools, name, args):
    return next(t for t in tools if t.name == name).handler(args)


def mk(agent, store, unit):
    return tools_for(agent, store, CLAUSES, unit)


def fset(store, techniques=("requirement",), clauses=("2.1",)):
    store.add(FeatureSet(id="FS-0001", objective="o", priority="high", techniques=list(techniques),
                         completion_criterion="c", clause_ids=list(clauses)))


@pytest.fixture
def analyst(store):
    fset(store)
    return mk("analyst", store, "2.1")


def item(store, **kw):
    d = dict(id="CI-0001", source_id="R-0001", clause_id="2.1", test_condition_id=None, ics_item_id=None,
             purpose="p", priority="high", check="nominal", kind="nominal", group="valid_behaviour",
             feasible=True, infeasible_reason=None)
    store.add(CoverageItem(**d | kw))


def case(store, review="pending", rejections=0):
    store.add(TestCase(id="TC-0001", coverage_item_id="CI-0001", source_id="R-0001", kind="nominal",
                       priority="high", objective="o", preconditions=[], inputs=[], steps=["s"],
                       expected_result="e", pass_criteria="p", ics_selection=[], review=review,
                       defect="bad" if review == "rejected" else None, rejections=rejections))


def designer_store(store):
    fset(store)
    call(mk("analyst", store, "2.1"), "record_requirement", REQ_ARGS)
    return mk("designer", store, "R-0001#1")


def test_agents_get_their_tools(store):
    names = {a: {t.name for t in mk(a, store, "x")} for a in ("planner", "analyst", "designer", "reviewer")}
    assert {"read_clause", "search_standard", "record_gap", "finish_unit"} <= names["planner"] & names["reviewer"]
    assert "declare_role" in names["planner"] and "declare_role" not in names["analyst"]
    assert "write_test_case" in names["designer"] and "reject_case" in names["reviewer"]
    for t in mk("analyst", store, "x"):
        assert t.schema["additionalProperties"] is False and set(t.schema["required"]) == set(t.schema["properties"])


def test_read_and_search(store):
    t = mk("planner", store, "outline")
    assert "nonce" in call(t, "read_clause", {"clause_id": "2.1"}).text
    assert call(t, "read_clause", {"clause_id": "9"}).is_error
    assert call(t, "search_standard", {"text": "LINE ONE"}).text == "2.2: Line one."
    assert "no match" in call(t, "search_standard", {"text": "zzz"}).text.lower()
    assert len(call(t, "search_standard", {"text": "e"}).text.splitlines()) <= 10


def test_every_call_is_logged(store):
    t = mk("planner", store, "outline")
    call(t, "read_clause", {"clause_id": "2.1"})
    call(t, "read_clause", {"clause_id": "9"})
    assert [(e["name"], e["accepted"]) for e in store.events if e["kind"] == "tool"] == [
        ("read_clause", True), ("read_clause", False)]


def test_missing_field_names_the_field(store):
    r = call(mk("planner", store, "outline"), "record_gap", {"target": None})
    assert r.is_error and "reason" in r.text


def test_unknown_field_wrong_type_and_vocabulary(analyst):
    assert "colour" in call(analyst, "record_requirement", REQ_ARGS | {"colour": 1}).text
    r = call(analyst, "record_requirement", REQ_ARGS | {"modality": "must"})
    assert r.is_error and "modality" in r.text and "shall_not" in r.text
    assert "conditions" in call(analyst, "record_requirement", REQ_ARGS | {"conditions": "x"}).text


def test_planner(store):
    t = mk("planner", store, "outline")
    assert not call(t, "declare_role", {"name": "reader", "description": "d"}).is_error
    assert store.roles == {"reader": "d"}
    assert call(t, "declare_role", {"name": " ", "description": "d"}).is_error
    fs = {"objective": "o", "priority": "high", "techniques": ["scenario"], "completion_criterion": "c",
          "clause_ids": ["2.1"]}
    assert call(t, "define_feature_set", fs | {"techniques": ["magic"]}).is_error
    assert call(t, "define_feature_set", fs | {"clause_ids": ["9"]}).is_error
    assert not call(t, "define_feature_set", fs).is_error
    assert list(store.feature_sets) == ["FS-0001"]
    r = call(t, "define_feature_set", fs)  # clause assigned twice
    assert r.is_error and "2.1" in r.text and len(store.feature_sets) == 1
    assert not call(t, "exclude_clause", {"clause_id": "2.2", "reason": "scope"}).is_error
    assert store.excluded == {"2.2": "scope"}
    assert call(t, "exclude_clause", {"clause_id": "2.1", "reason": "x"}).is_error  # assigned
    assert call(t, "exclude_clause", {"clause_id": "2.2", "reason": ""}).is_error
    assert call(t, "define_feature_set", fs | {"clause_ids": ["2.2"]}).is_error  # excluded


def test_quote_must_be_verbatim(store, analyst):
    r = call(analyst, "record_requirement", REQ_ARGS | {"source_quote": "The reader must send."})
    assert r.is_error and "source_quote" in r.text and not store.requirements
    assert call(analyst, "record_requirement", REQ_ARGS | {"source_quote": ""}).is_error


def test_whitespace_in_quote_is_tolerated(store, analyst):
    r = call(analyst, "record_requirement", REQ_ARGS | {"source_quote": "may carry  a nonce\nof 8 to 64 bytes."})
    assert not r.is_error and len(store.requirements) == 1


def test_unknown_role_is_refused(store, analyst):
    assert call(analyst, "record_requirement", REQ_ARGS | {"role": "ghost"}).is_error
    store.event("role", name="reader", description="d")
    assert not call(analyst, "record_requirement", REQ_ARGS | {"role": "reader"}).is_error


def test_shall_requirement_has_no_ics(store, analyst):
    r = call(analyst, "record_requirement", REQ_ARGS)
    assert "R-0001" in r.text and not store.ics and not store.coverage_items


def test_may_requirement_builds_the_chain(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS | {"modality": "may"})
    (ics,), (ci,) = store.ics.values(), store.coverage_items.values()
    assert ci.check == "capability" and ci.ics_item_id == ics.id and ci.priority == "low"
    assert ci.test_condition_id is None and ci.feasible and ci.clause_id == "2.1"


def test_recording_an_optional_object_builds_the_chain(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    assert len(store.objects) == 1 and len(store.ics) == 1
    assert [c.check for c in store.coverage_items.values()] == ["capability", "absence"]


def test_mandatory_object_gets_presence_item(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS)
    assert [c.check for c in store.coverage_items.values()] == ["presence"] and not store.ics


def test_set_ics_condition(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional", "name": "b"})
    ok = call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "if a", "depends_on": "O-0001"})
    assert not ok.is_error
    assert store.ics["ICS-0002"].status == "c" and store.ics["ICS-0002"].depends_on == "ICS-0001"
    assert call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "c", "depends_on": "O-9"}).is_error
    assert call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "", "depends_on": None}).is_error
    call(analyst, "record_requirement", REQ_ARGS)  # shall: no ICS item
    r = call(analyst, "set_ics_condition", {"source_id": "R-0001", "condition": "c", "depends_on": None})
    assert r.is_error and "optional" in r.text


def test_group_of_one(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    assert call(analyst, "set_ics_group", {"source_ids": ["O-0001"], "group": "1"}).is_error


def test_group_creates_missing_items(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    call(analyst, "record_object", OBJECT_ARGS | {"name": "b"})  # mandatory: no item yet
    assert call(analyst, "set_ics_group", {"source_ids": ["O-0001", "O-9"], "group": "1"}).is_error
    r = call(analyst, "set_ics_group", {"source_ids": ["O-0001", "O-0002"], "group": "1"})
    assert not r.is_error and {i.status for i in store.ics.values()} == {"o.n"}
    assert {i.group for i in store.ics.values()} == {"1"} and len(store.ics) == 2
    assert [c.check for c in store.coverage_items.values() if c.source_id == "O-0002"] == ["presence", "capability"]


def test_set_ics_value(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    assert not call(analyst, "set_ics_value", {"source_id": "R-0001", "what": "time-out in s"}).is_error
    v = store.ics["ICS-0001"]
    assert (v.kind, v.status, v.feature) == ("value", "o", "time-out in s")
    assert call(analyst, "set_ics_value", {"source_id": "R-9", "what": "x"}).is_error


def tcond(**kw):
    return {"source_id": "R-0001", "description": "d", "priority": "high", "technique": "requirement",
            "parameters": {}} | kw


def test_test_condition_enumerates(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS | {"modality": "should"})
    r = call(analyst, "record_test_condition", tcond())
    assert not r.is_error and len(store.conditions) == 1
    new = [c for c in store.coverage_items.values() if c.test_condition_id]
    assert [c.check for c in new] == ["nominal", "negative"]
    assert all(c.ics_item_id == "ICS-0001" and c.priority == "high" for c in new)


def test_technique_outside_the_strategy(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    r = call(analyst, "record_test_condition", tcond(technique="scenario", parameters={"main": "m", "alternatives": []}))
    assert r.is_error and "requirement" in r.text and not store.conditions


def test_technique_inside_the_strategy(store):
    fset(store, ("scenario",))
    t = mk("analyst", store, "2.1")
    call(t, "record_requirement", REQ_ARGS)
    r = call(t, "record_test_condition", tcond(technique="scenario", parameters={"main": "m", "alternatives": ["a"]}))
    assert not r.is_error and len(store.coverage_items) == 2


def test_incomplete_parameters(store):
    fset(store, ("boundary_value_analysis",))
    t = mk("analyst", store, "2.1")
    call(t, "record_requirement", REQ_ARGS)
    r = call(t, "record_test_condition",
             tcond(technique="boundary_value_analysis", parameters={"min": None, "max": None}))
    assert r.is_error and "min" in r.text and not store.conditions


def test_condition_source_must_belong_to_unit(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    assert call(analyst, "record_test_condition", tcond(source_id="R-9")).is_error
    assert call(mk("analyst", store, "2.2"), "record_test_condition", tcond()).is_error


def test_mark_infeasible(store):
    d = designer_store(store)
    item(store)
    assert call(d, "mark_infeasible", {"coverage_item_id": "CI-0001", "reason": ""}).is_error
    assert call(d, "mark_infeasible", {"coverage_item_id": "CI-9", "reason": "r"}).is_error
    assert not call(d, "mark_infeasible", {"coverage_item_id": "CI-0001", "reason": "no way"}).is_error
    i = store.coverage_items["CI-0001"]
    assert not i.feasible and i.infeasible_reason == "no way"
    g = store.gaps[0]
    assert (g.target, g.clause_id, g.stage, g.reason) == ("CI-0001", "2.1", "generate", "no way")
    assert call(d, "write_test_case", CASE_ARGS).is_error


def test_write_test_case(store):
    d = designer_store(store)
    call(mk("analyst", store, "2.1"), "record_requirement", REQ_ARGS | {"modality": "may", "name": "n"})
    item(store, id="CI-0009", source_id="R-0001")
    assert not call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": "CI-0009"}).is_error
    t = store.test_cases["TC-0001"]
    assert (t.kind, t.priority, t.source_id, t.review, t.rejections) == ("nominal", "high", "R-0001", "pending", 0)


def test_test_case_checks(store):
    d = designer_store(store)
    item(store)
    bad = [{"steps": []}, {"steps": [" "]}, {"objective": ""}, {"pass_criteria": " "}, {"expected_result": ""},
           {"steps": ["a", "Accepted"]}, {"coverage_item_id": "CI-9"}]
    for b in bad:
        assert call(d, "write_test_case", CASE_ARGS | b).is_error, b
    assert not store.test_cases
    call(d, "write_test_case", CASE_ARGS)
    assert call(d, "write_test_case", CASE_ARGS).is_error  # pending
    store.add(store.test_cases["TC-0001"].model_copy(update={"review": "accepted"}))
    assert call(d, "write_test_case", CASE_ARGS).is_error  # accepted
    assert len(store.test_cases) == 1


def test_rewrite_after_rejection_is_allowed(store):
    d = designer_store(store)
    item(store)
    case(store, "rejected", rejections=1)
    assert not call(d, "write_test_case", CASE_ARGS | {"objective": "new"}).is_error
    t = store.test_cases["TC-0001"]
    assert len(store.test_cases) == 1 and t.objective == "new" and t.review == "pending"
    assert t.rejections == 1 and t.defect == "bad"  # the last defect raised against it is kept


def test_reviewer(store):
    designer_store(store)
    item(store)
    case(store)
    r = mk("reviewer", store, "FS-0001")
    assert call(r, "reject_case", {"test_case_id": "TC-0001", "defect": ""}).is_error
    assert call(r, "accept_case", {"test_case_id": "TC-9"}).is_error
    assert not call(r, "reject_case", {"test_case_id": "TC-0001", "defect": "vague"}).is_error
    t = store.test_cases["TC-0001"]
    assert (t.review, t.defect, t.rejections) == ("rejected", "vague", 1)
    assert call(r, "accept_case", {"test_case_id": "TC-0001"}).is_error  # not pending
    store.add(t.model_copy(update={"review": "pending"}))
    assert not call(r, "accept_case", {"test_case_id": "TC-0001"}).is_error
    assert store.test_cases["TC-0001"].review == "accepted"
    other = mk("reviewer", store, "FS-0002")
    assert call(other, "accept_case", {"test_case_id": "TC-0001"}).is_error


def test_record_gap(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    assert call(analyst, "record_gap", {"target": None, "reason": ""}).is_error
    assert call(analyst, "record_gap", {"target": "R-9", "reason": "r"}).is_error
    call(analyst, "record_gap", {"target": None, "reason": "unusable sentence"})
    call(analyst, "record_gap", {"target": "R-0001", "reason": "r"})
    assert [(g.target, g.clause_id, g.stage) for g in store.gaps] == [(None, "2.1", "extract"), ("R-0001", "2.1", "model")]
    p = mk("planner", store, "outline")
    call(p, "record_gap", {"target": None, "reason": "r"})
    assert (store.gaps[-1].clause_id, store.gaps[-1].stage) == ("", "extract")
    item(store)
    call(mk("designer", store, "R-0001#1"), "record_gap", {"target": "CI-0001", "reason": "r"})
    assert (store.gaps[-1].clause_id, store.gaps[-1].stage) == ("2.1", "generate")
    assert "sentence" in next(t for t in analyst if t.name == "record_gap").description


def test_finish_unit_lists_open_items(store, analyst):
    r = call(analyst, "finish_unit", {})
    assert r.is_error and not r.ends_session and "Field detail is optional." in r.text
    for s in CLAUSE.sentences:
        call(analyst, "record_gap", {"target": None, "reason": s})
    r = call(analyst, "finish_unit", {})
    assert not r.is_error and r.ends_session and r.text == "unit complete"


def test_finish_unit_caps_the_list(store):
    p = mk("planner", store, "outline")
    many = {f"c{i}": Clause(id=f"c{i}", title="t", text="x", normative=True, sentences=["x."]) for i in range(30)}
    r = tools_for("planner", store, many, "outline")
    out = call(r, "finish_unit", {})
    assert out.is_error and len(out.text.splitlines()) <= 22 and "10 more" in out.text


def test_search_caps_at_ten_hits(store):
    many = {f"c{i}": Clause(id=f"c{i}", title="t", text="match here\nmatch again", normative=True, sentences=[])
            for i in range(8)}
    out = call(tools_for("planner", store, many, "outline"), "search_standard", {"text": "match"})
    assert len(out.text.splitlines()) == 10


def test_group_clears_condition_and_condition_clears_group(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional", "name": "b"})
    call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "c", "depends_on": "O-0001"})
    call(analyst, "set_ics_group", {"source_ids": ["O-0001", "O-0002"], "group": "1"})
    i = store.ics["ICS-0002"]
    assert (i.status, i.group, i.condition, i.depends_on) == ("o.n", "1", None, None)
    call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "c", "depends_on": None})
    i = store.ics["ICS-0002"]
    assert (i.status, i.group, i.condition) == ("c", None, "c")


def test_mark_infeasible_twice_or_with_live_case(store):
    d = designer_store(store)
    item(store)
    item(store, id="CI-0002")
    case(store)
    r = call(d, "mark_infeasible", {"coverage_item_id": "CI-0001", "reason": "r"})
    assert r.is_error and "TC-0001" in r.text and store.coverage_items["CI-0001"].feasible
    assert not call(d, "mark_infeasible", {"coverage_item_id": "CI-0002", "reason": "r"}).is_error
    r = call(d, "mark_infeasible", {"coverage_item_id": "CI-0002", "reason": "r"})
    assert r.is_error and "already" in r.text and len(store.gaps) == 1


def test_case_carries_ics_selection_and_second_rewrite_is_refused(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional", "name": "b"})
    call(analyst, "set_ics_condition", {"source_id": "O-0002", "condition": "c", "depends_on": "O-0001"})
    item(store, id="CI-0009", source_id="O-0002")
    d = mk("designer", store, "O-0002#1")
    assert not call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": "CI-0009"}).is_error
    t = store.test_cases["TC-0001"]
    assert t.ics_selection == ["ICS-0002", "ICS-0001"]
    store.add(t.model_copy(update={"review": "rejected", "defect": "d", "rejections": 1}))
    assert not call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": "CI-0009"}).is_error
    assert call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": "CI-0009"}).is_error


def test_duplicate_requirement_or_object_is_refused(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    r = call(analyst, "record_requirement", REQ_ARGS | {"name": "other", "source_quote": "The reader  shall\nsend a request."})
    assert r.is_error and "R-0001" in r.text and len(store.requirements) == 1
    # one sentence can state two requirements: same quote, another text, is kept
    assert not call(analyst, "record_requirement", REQ_ARGS | {"text": "The request shall be sent by the reader only."}).is_error
    assert len(store.requirements) == 2
    call(analyst, "record_object", OBJECT_ARGS)
    r = call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    assert r.is_error and "O-0001" in r.text and len(store.objects) == 1
    assert not call(analyst, "record_object", OBJECT_ARGS | {"name": "other"}).is_error  # another name: kept
    # a requirement and an object may share a quote
    assert not call(analyst, "record_object", OBJECT_ARGS | {"source_quote": REQ_ARGS["source_quote"]}).is_error


def test_duplicate_test_condition_is_refused(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    call(analyst, "record_test_condition", tcond())
    r = call(analyst, "record_test_condition", tcond(description="again", priority="low"))
    assert r.is_error and "TCOND-0001" in r.text and len(store.conditions) == 1


def test_short_quote_is_refused(store, analyst):
    r = call(analyst, "record_requirement", REQ_ARGS | {"source_quote": "a"})
    assert r.is_error and "three words" in r.text and not store.requirements
    assert call(analyst, "record_requirement", REQ_ARGS | {"source_quote": "send a"}).is_error
    assert not call(analyst, "record_requirement", REQ_ARGS | {"source_quote": "send a request"}).is_error
    assert call(analyst, "record_object", OBJECT_ARGS | {"name": "nonce", "source_quote": "a"}).is_error
    assert not call(analyst, "record_object", OBJECT_ARGS | {"name": "nonce", "source_quote": "nonce"}).is_error


def test_handler_exception_becomes_an_internal_error(store, monkeypatch):
    from planharness import tools

    def broken(c, a):
        raise KeyError("boom")

    agents, desc, schema, _ = tools._TOOLS["read_clause"]
    monkeypatch.setitem(tools._TOOLS, "read_clause", (agents, desc, schema, broken))
    r = call(mk("planner", store, "outline"), "read_clause", {"clause_id": "2.1"})
    assert r.is_error and r.text == "internal error: KeyError: 'boom'"
    assert [(e["name"], e["accepted"]) for e in store.events if e["kind"] == "tool"] == [("read_clause", False)]


def test_absence_case_selects_the_item_answered_no(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS | {"presence": "optional"})
    capability, absence = store.coverage_items.values()
    d = mk("designer", store, "O-0001#1")
    call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": capability.id})
    call(d, "write_test_case", CASE_ARGS | {"coverage_item_id": absence.id})
    assert [t.ics_selection for t in store.test_cases.values()] == [["ICS-0001"], ["!ICS-0001"]]


def test_planner_gap_on_a_clause_and_scope(store):
    p = tools_for("planner", store, CLAUSES, "outline", {"2.1": CLAUSE})
    assert not call(p, "record_gap", {"target": "2.2", "reason": "unreadable table"}).is_error
    g = store.gaps[-1]
    assert (g.target, g.clause_id, g.stage) == (None, "2.2", "extract")
    fs = {"objective": "o", "priority": "high", "techniques": ["requirement"], "completion_criterion": "c"}
    assert "outline" in call(p, "define_feature_set", fs | {"clause_ids": ["2.2"]}).text  # outside the selection
    assert "Line one." in call(p, "read_clause", {"clause_id": "2.2"}).text  # still readable
    assert not call(p, "define_feature_set", fs | {"clause_ids": ["2.1"]}).is_error
    assert not call(p, "finish_unit", {}).is_error  # the gate checks the selection only


def test_declare_role_uses_neutral_vocabulary(store):
    desc = next(t for t in mk("planner", store, "outline") if t.name == "declare_role").description
    assert "client and a server" in desc and "reader" not in desc


def test_reviewer_acts_only_on_the_sample(store):
    designer_store(store)
    for n in range(1, 5):
        store.add(TestCase(id=f"TC-{n:04d}", coverage_item_id="CI-0001", source_id="R-0001", kind="nominal",
                           priority="high", objective="o", preconditions=[], inputs=[], steps=["s"],
                           expected_result="e", pass_criteria="p", ics_selection=[], review="pending", defect=None,
                           rejections=0))
    r = mk("reviewer", store, "FS-0001")
    for name, args in (("accept_case", {}), ("reject_case", {"defect": "d"})):
        res = call(r, name, {"test_case_id": "TC-0004"} | args)
        assert res.is_error and "not in this unit's sample" in res.text
    assert not call(r, "reject_case", {"test_case_id": "TC-0003", "defect": "d"}).is_error


def test_ics_item_needs_a_role_when_roles_are_declared(store, analyst):
    may = REQ_ARGS | {"modality": "may", "text": "The request may carry a nonce.",
                      "source_quote": "The request may carry a nonce of 8 to 64 bytes."}
    assert not call(analyst, "record_requirement", may).is_error  # no role declared: nothing to ask it of
    store.event("role", name="reader", description="d")
    optional = OBJECT_ARGS | {"presence": "optional"}
    r = call(analyst, "record_object", optional)
    assert r.is_error and "asked of one role" in r.text and not store.objects
    assert not call(analyst, "record_object", optional | {"role": "reader"}).is_error
    assert not call(analyst, "record_object", OBJECT_ARGS | {"name": "other"}).is_error  # mandatory: no ICS item
    assert call(analyst, "set_ics_value", {"source_id": "O-0002", "what": "its size"}).is_error


def test_relation_needs_no_place_in_the_strategy(store, analyst):
    call(analyst, "record_object", OBJECT_ARGS)
    r = call(analyst, "record_test_condition", {
        "source_id": "O-0001", "description": "d", "priority": "high", "technique": "relation",
        "parameters": {"related": "request", "rule": "detail repeats the request id"}})
    assert not r.is_error and [i.check for i in store.coverage_items.values()][-2:] == ["consistency", "consistency"]


def test_tool_events_name_their_unit(store, analyst):
    call(analyst, "record_requirement", REQ_ARGS)
    assert [(e["agent"], e["unit"]) for e in store.events if e["kind"] == "tool"] == [("analyst", "2.1")]
