from planharness.models import CoverageItem, TestCase, TestCondition, TestObject
from planharness.techniques import coverage, enumerate_items, parameter_errors

OBJ = TestObject(id="o1", clause_id="5", name="Size", kind="field", direction="received", presence="mandatory",
                 condition=None, type=None, value_domain=None, size=None, relations=[], applies_when=[],
                 source_quote="q", origin="x", role=None)


def cond(technique, parameters):
    return TestCondition(id="c1", source_id="o1", description="d", priority="high", technique=technique,
                         parameters=parameters)


def checks(technique, parameters):
    return [d[0] for d in enumerate_items(cond(technique, parameters), OBJ)]


def test_equivalence_partitioning():  # 29119-4 5.2.1: one item per partition
    assert checks("equivalence_partitioning", {"valid": ["a", "b"], "invalid": ["c"]}) == [
        "value_valid", "value_valid", "value_invalid"]


def test_boundary_two_value():  # 5.2.3: on each boundary and just outside
    assert checks("boundary_value_analysis", {"min": "8", "max": "64"}) == [
        "boundary_min", "boundary_outside", "boundary_max", "boundary_outside"]
    assert checks("boundary_value_analysis", {"min": None, "max": "64"}) == ["boundary_max", "boundary_outside"]


def test_syntax():  # 5.2.4: an option per alternative, a mutation per rule
    assert checks("syntax", {"alternatives": ["x", "y"], "rules": ["r"]}) == [
        "encoding_valid", "encoding_valid", "encoding_invalid"]


def test_decision_table():  # 5.2.6: all true, then each one false
    assert checks("decision_table", {"conditions": ["p", "q"]}) == [
        "condition_true", "condition_false", "condition_false"]


def test_state_transition():  # 5.2.8, 0-switch
    assert checks("state_transition", {"valid_transitions": ["idle->busy"], "invalid_events": ["data in idle"]}) == [
        "nominal", "inopportune"]


def test_scenario():  # 5.2.9
    assert checks("scenario", {"main": "m", "alternatives": ["a"]}) == ["nominal", "negative"]


def test_requirement():  # X.291 10.3.5
    assert checks("requirement", {}) == ["nominal", "negative"]


def test_groups_and_kinds():  # X.291 10.2.1: invalid side -> invalid_behaviour, invalid event -> inopportune
    d = enumerate_items(cond("boundary_value_analysis", {"min": "8", "max": None}), OBJ)
    assert [(k, g) for _, k, g, _ in d] == [("boundary", "valid_behaviour"), ("boundary", "invalid_behaviour")]
    d = enumerate_items(cond("state_transition", {"valid_transitions": ["a"], "invalid_events": ["e"]}), OBJ)
    assert [(k, g) for _, k, g, _ in d] == [("nominal", "valid_behaviour"), ("negative", "inopportune_behaviour")]
    d = enumerate_items(cond("decision_table", {"conditions": ["p"]}), OBJ)
    assert [(k, g) for _, k, g, _ in d] == [("nominal", "valid_behaviour"), ("negative", "invalid_behaviour")]


def test_purpose_names_source_and_variation():
    d = enumerate_items(cond("equivalence_partitioning", {"valid": ["even"], "invalid": []}), OBJ)
    assert "Size" in d[0][3] and "even" in d[0][3]


def test_parameter_errors():
    assert parameter_errors("boundary_value_analysis", {"min": None, "max": None})
    assert parameter_errors("decision_table", {}) and not parameter_errors("requirement", {})
    assert parameter_errors("equivalence_partitioning", {"valid": [], "invalid": []})
    assert not parameter_errors("scenario", {"main": "m", "alternatives": []})
    assert parameter_errors("scenario", {"main": 1, "alternatives": []})


def test_conditions_that_yield_no_item_are_refused():
    assert parameter_errors("syntax", {"alternatives": [], "rules": []})
    assert parameter_errors("state_transition", {"valid_transitions": [], "invalid_events": []})
    assert parameter_errors("scenario", {"main": " ", "alternatives": ["a"]})
    assert not parameter_errors("syntax", {"alternatives": [], "rules": ["r"]})
    assert not parameter_errors("state_transition", {"valid_transitions": [], "invalid_events": ["e"]})


def item(i, feasible=True):
    return CoverageItem(id=i, source_id="o1", clause_id="5", test_condition_id=None, ics_item_id=None, purpose="p",
                        priority="high", check="nominal", kind="nominal", group="valid_behaviour",
                        feasible=feasible, infeasible_reason=None if feasible else "r")


def case(item_id, review="pending"):
    return TestCase(id="t" + item_id + review, coverage_item_id=item_id, source_id="o1", kind="nominal",
                    priority="high", objective="o", preconditions=[], inputs=[], steps=[], expected_result="e",
                    pass_criteria="p", ics_selection=[], review=review, defect=None, rejections=0)


def test_coverage_counts_infeasible_apart():  # 29119-4 6.1: covered, identified, infeasible
    items = [item("a"), item("b"), item("c", feasible=False)]
    assert coverage(items, [case("a"), case("b", "rejected"), case("c")]) == (1, 3, 1)


# ---- the side of the source ----------------------------------------------------------------------------------
def drafts(technique, parameters, **source):
    return enumerate_items(cond(technique, parameters), OBJ.model_copy(update=source))


def test_nothing_invalid_is_addressed_to_the_producer():
    """The tester cannot inject an invalid value into the implementation that produces it: each rule is checked
    on the output, and it gets no invalid-behaviour item."""
    alone = drafts("syntax", {"alternatives": [], "rules": ["r"]}, direction="produced")
    assert [(d[0], d[2]) for d in alone] == [("encoding_valid", "valid_behaviour")]
    assert alone[0][3] == "Verify that Size, as produced by the implementation, satisfies the rule r."
    assert [(d[0], d[2]) for d in drafts("syntax", {"alternatives": [], "rules": ["r"]})] == [
        ("encoding_invalid", "invalid_behaviour")]  # received: the violation is what is sent
    assert [d[0] for d in drafts("boundary_value_analysis", {"min": "1", "max": None}, direction="produced")] == [
        "boundary_min"]
    assert [d[0] for d in drafts("requirement", {}, direction="internal")] == ["nominal"]
    assert [d[0] for d in drafts("requirement", {})] == ["nominal", "negative"]


def test_a_condition_always_yields_an_item():
    only_invalid = drafts("equivalence_partitioning", {"valid": [], "invalid": ["zero"]}, direction="produced")
    assert [(d[0], d[2]) for d in only_invalid] == [("value_valid", "valid_behaviour")]
    assert "never takes a value in the invalid partition zero" in only_invalid[0][3]


def test_relation_gives_consistency_items():
    p = {"related": "Total", "rule": "Size is not larger than Total"}
    assert parameter_errors("relation", p) == [] and parameter_errors("relation", {"related": "Total"}) != []
    assert [(d[0], d[1], d[2]) for d in drafts("relation", p)] == [
        ("consistency", "nominal", "valid_behaviour"), ("consistency", "negative", "invalid_behaviour")]
    assert [(d[0], d[2]) for d in drafts("relation", p, direction="produced")] == [("consistency", "valid_behaviour")]


def test_requirement_violations_one_item_each_and_none_for_a_permission():
    from planharness.models import Requirement
    r = Requirement(id="R-1", clause_id="5", name="verify", text="The reader shall verify the signature.",
                    modality="shall", conditions=[], applies_when=[], source_quote="q", role=None)
    c = TestCondition(id="c1", source_id="R-1", description="d", priority="high", technique="requirement",
                      parameters={"violations": ["wrong key", "altered payload"]})
    d = enumerate_items(c, r)
    assert [(x[0], x[2]) for x in d] == [("nominal", "valid_behaviour"), ("negative", "invalid_behaviour"),
                                         ("negative", "invalid_behaviour")]
    assert d[1][3] == "Check that this violation is detected: wrong key (of verify: The reader shall verify the signature)."
    assert [x[0] for x in enumerate_items(c, r.model_copy(update={"direction": "produced"}))] == ["nominal"]
    assert [x[0] for x in enumerate_items(c, r.model_copy(update={"modality": "may"}))] == ["nominal"]
    assert parameter_errors("requirement", {}) == [] and parameter_errors("requirement", {"violations": "x"}) != []
