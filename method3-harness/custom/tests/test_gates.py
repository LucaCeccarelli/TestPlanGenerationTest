from planharness.gates import BATCH, batch_items, open_details, open_items, review_sample, traceability_errors
from planharness.models import (Clause, CoverageItem, FeatureSet, Gap, ICSItem, Requirement, TestCase,
                                TestCondition, TestObject)
from planharness.store import Store


def clause(id, sentences, normative=True):
    return Clause(id=id, title="t", text=" ".join(sentences), normative=normative, sentences=sentences)


def req(id="R-0001", clause_id="2", quote="The reader shall send a request."):
    return Requirement(id=id, clause_id=clause_id, name="n", text="t", modality="shall", conditions=[],
                       applies_when=[], source_quote=quote, role=None)


def fs(id="FS-0001", clause_ids=("2",)):
    return FeatureSet(id=id, objective="o", priority="high", techniques=["requirement"],
                      completion_criterion="c", clause_ids=list(clause_ids))


def cond(id="TCOND-0001", source_id="R-0001"):
    return TestCondition(id=id, source_id=source_id, description="d", priority="high", technique="requirement",
                         parameters={})


def item(n, source_id="R-0001", feasible=True, **kw):
    d = dict(id=f"CI-{n:04d}", source_id=source_id, clause_id="2", test_condition_id=None, ics_item_id=None,
             purpose="p", priority="high", check="nominal", kind="nominal", group="valid_behaviour",
             feasible=feasible, infeasible_reason=None if feasible else "r")
    return CoverageItem(**{**d, **kw})


def case(n, ci, source_id="R-0001", review="pending"):
    return TestCase(id=f"TC-{n:04d}", coverage_item_id=ci, source_id=source_id, kind="nominal", priority="high",
                    objective="o", preconditions=[], inputs=[], steps=[], expected_result="e", pass_criteria="p",
                    ics_selection=[], review=review, defect=None, rejections=0)


def ics(id="ICS-0001", source_id="R-0001", depends_on=None):
    return ICSItem(id=id, source_id=source_id, role=None, feature="f", kind="support", status="o", group=None,
                   condition=None, depends_on=depends_on)


def store(tmp_path):
    return Store.open(str(tmp_path / "j.jsonl"))


def test_plan_gate(tmp_path):
    s = store(tmp_path)
    clauses = {c.id: c for c in [clause("1", ["A."]), clause("2", ["B."]), clause("3", ["C."]),
                                 clause("4", ["D."]), clause("5", [], normative=True),
                                 clause("6", ["E."], normative=False)]}
    s.add(fs("FS-0001", ["1", "3"]))
    s.add(fs("FS-0002", ["3"]))
    s.event("exclude", clause_id="4", reason="r")
    lines = open_items(s, clauses, "plan", "outline")
    assert len(lines) == 2
    assert "2" in lines[0] and "unassigned" in lines[0]
    assert "3" in lines[1] and "several" in lines[1]
    s.add(fs("FS-0003", ["2"]))
    s.event("exclude", clause_id="3", reason="r")
    assert open_items(s, clauses, "plan", "outline") == []


def test_plan_gate_passes(tmp_path):
    s = store(tmp_path)
    s.add(fs("FS-0001", ["2"]))
    assert open_items(s, {"2": clause("2", ["B."])}, "plan", "outline") == []


def test_analyse_gate(tmp_path):
    s = store(tmp_path)
    c = {"2": clause("2", ["The reader shall send a request.", "The device shall   answer.", "It may log."])}
    s.add(req(quote="The reader shall send a request."))
    s.add(req("R-0002", quote="The device shall answer."))  # whitespace aside
    s.add(Gap(target=None, clause_id="2", stage="extract", reason="It may log."))
    s.add(cond("TCOND-0001", "R-0001"))
    s.add(item(1, "R-0002"))  # a coverage item is not enough for a requirement
    assert [t for k, t, _ in open_details(s, c, "analyse", "2")] == ["R-0002"]
    s.add(Gap(target="R-0002", clause_id="2", stage="model", reason="no technique applies"))
    assert open_items(s, c, "analyse", "2") == []


def obj(id="O-0001"):
    return TestObject(id=id, clause_id="2", name="status", kind="field", direction="produced", presence="mandatory",
                      condition=None, type=None, value_domain=None, size=None, relations=[], applies_when=[],
                      source_quote="The reader shall send a request.", origin="prose", role=None)


def test_analyse_gate_object_needs_a_condition_a_gap_or_an_ics_item(tmp_path):
    s = store(tmp_path)
    c = {"2": clause("2", ["The reader shall send a request."])}
    s.add(obj())
    s.add(cond("TCOND-0001", "R-0001"))  # a condition of another source
    s.add(item(1, "O-0001", test_condition_id="TCOND-0001"))  # an item from a condition: not ICS-derived
    assert [t for k, t, _ in open_details(s, c, "analyse", "2")] == ["O-0001"]
    s.add(item(2, "O-0001", check="presence"))  # derived by the ICS rules: no test condition
    assert open_items(s, c, "analyse", "2") == []
    s.add(obj().model_copy(update={"type": "tstr"}))  # a stated attribute calls for a test condition
    assert [t for k, t, _ in open_details(s, c, "analyse", "2")] == ["O-0001"]


def test_analyse_gate_sentence_open(tmp_path):
    s = store(tmp_path)
    c = {"2": clause("2", ["The reader shall send a request.", "The device shall answer."])}
    s.add(req())
    s.add(cond())
    lines = open_items(s, c, "analyse", "2")
    assert len(lines) == 1 and "The device shall answer." in lines[0]


def test_analyse_gate_quote_longer_than_sentence(tmp_path):
    s = store(tmp_path)
    c = {"2": clause("2", ["The reader shall send."])}
    s.add(req(quote="The reader shall send. The device shall answer."))
    s.add(cond())
    assert open_items(s, c, "analyse", "2") == []


def test_analyse_gate_source_without_condition(tmp_path):
    s = store(tmp_path)
    c = {"2": clause("2", ["The reader shall send a request."])}
    s.add(req())
    lines = open_items(s, c, "analyse", "2")
    assert len(lines) == 1 and "R-0001" in lines[0]
    s.add(Gap(target="R-0001", clause_id="2", stage="model", reason="nothing to test"))
    assert open_items(s, c, "analyse", "2") == []


def test_batches(tmp_path):
    s = store(tmp_path)
    s.add(req())
    s.add(req("R-0002"))
    for n in range(1, 13):
        s.add(item(n))
    s.add(item(13, "R-0002"))
    assert BATCH == 10
    assert [i.id for i in batch_items(s, "R-0001#1")] == [f"CI-{n:04d}" for n in range(1, 11)]
    assert [i.id for i in batch_items(s, "R-0001#2")] == ["CI-0011", "CI-0012"]
    assert batch_items(s, "R-0001#3") == []


def test_design_gate(tmp_path):
    s = store(tmp_path)
    s.add(req())
    for n in range(1, 6):
        s.add(item(n, feasible=n != 2))
    s.add(case(1, "CI-0001"))
    s.add(case(2, "CI-0003", review="rejected"))
    s.add(Gap(target="CI-0004", clause_id="2", stage="generate", reason="r"))
    lines = open_items(s, {}, "design", "R-0001#1")
    assert len(lines) == 2
    assert "CI-0003" in lines[0] and "CI-0005" in lines[1]
    s.add(case(3, "CI-0003"))
    s.add(case(4, "CI-0005"))
    assert open_items(s, {}, "design", "R-0001#1") == []


def test_review_sample_and_gate(tmp_path):
    s = store(tmp_path)
    s.add(req())
    s.add(req("R-0002", clause_id="9"))
    s.add(fs("FS-0001", ["2"]))
    for n in range(1, 6):
        s.add(item(n))
    s.add(case(1, "CI-0001", "R-0002"))  # other clause
    for n in range(2, 6):
        s.add(case(n, f"CI-{n:04d}"))
    assert [t.id for t in review_sample(s, "FS-0001")] == ["TC-0002", "TC-0003", "TC-0004"]
    s.add(case(2, "CI-0002", review="accepted"))
    lines = open_items(s, {}, "review", "FS-0001")
    assert len(lines) == 2 and "TC-0003" in lines[0] and "TC-0004" in lines[1]


def test_review_sample_is_round_robin_over_sources(tmp_path):
    s = store(tmp_path)
    for r in ("R-0001", "R-0002", "R-0003"):
        s.add(req(r))
    s.add(fs("FS-0001", ["2"]))
    s.add(item(1))
    for n, src in enumerate(["R-0003", "R-0001", "R-0001", "R-0001", "R-0002"], 1):  # case order differs from store order
        s.add(case(n, "CI-0001", src))
    assert [t.id for t in review_sample(s, "FS-0001")] == ["TC-0002", "TC-0005", "TC-0001"]
    s.add(case(5, "CI-0001", "R-0009"))  # its source is gone: TC-0005 drops out, R-0001's second case comes in
    assert [t.id for t in review_sample(s, "FS-0001")] == ["TC-0002", "TC-0001", "TC-0003"]


def test_traceability_errors_names_the_dangling_id(tmp_path):
    s = store(tmp_path)
    s.add(req())
    s.add(cond("TCOND-0001", "R-0001"))
    s.add(item(1, test_condition_id="TCOND-0001"))
    s.add(case(1, "CI-0001"))
    s.add(ics())
    assert traceability_errors(s) == []
    s.add(cond("TCOND-0002", "X-9"))
    s.add(item(2, source_id="R-0001", test_condition_id="TCOND-7", ics_item_id="ICS-7"))
    s.add(item(3, source_id="R-5"))
    s.add(case(2, "CI-9"))
    s.add(ics("ICS-0002", "R-0001", depends_on="ICS-8"))
    s.add(ics("ICS-0003", "O-4"))
    s.add(case(3, "CI-0001"))  # second non-rejected case for a feasible item
    errors = "\n".join(traceability_errors(s))
    for bad in ["TCOND-0002", "TCOND-7", "ICS-7", "R-5", "CI-9", "ICS-8", "ICS-0003", "CI-0001"]:
        assert bad in errors
    assert len(traceability_errors(s)) == 8


SENT = "The reader shall send a request within the allowed time."


def _analyse(tmp_path, *records):
    tmp_path = tmp_path / str(len(list(tmp_path.glob("*"))))
    tmp_path.mkdir()
    s = store(tmp_path)
    for r in records:
        s.add(r)
    s.add(cond())
    return open_items(s, {"2": clause("2", [SENT])}, "analyse", "2")


def test_analyse_gate_empty_or_tiny_quote_accounts_for_nothing(tmp_path):
    assert len(_analyse(tmp_path, req(quote=""))) == 1
    assert len(_analyse(tmp_path, req(quote="reader"))) == 1


def test_analyse_gate_fragment_quote_accounts(tmp_path):
    assert _analyse(tmp_path, req(quote="The reader shall send a request")) == []  # 31 chars


def test_analyse_gate_gap_reason(tmp_path):
    empty = Gap(target=None, clause_id="2", stage="extract", reason="")
    assert len(_analyse(tmp_path, req(quote="x"), empty)) == 1
    quoting = Gap(target=None, clause_id="2", stage="extract", reason=f"Skipped: {SENT}")
    assert _analyse(tmp_path, req(quote="x"), quoting) == []
    short = Gap(target=None, clause_id="2", stage="extract", reason="reader")
    assert len(_analyse(tmp_path, req(quote="x"), short)) == 1


def test_review_sample_skips_unknown_source(tmp_path):
    s = store(tmp_path)
    s.add(req())
    s.add(fs())
    s.add(item(1))
    s.add(case(1, "CI-0001", "R-9"))
    s.add(case(2, "CI-0001"))
    assert [t.id for t in review_sample(s, "FS-0001")] == ["TC-0002"]


def test_open_details_structured(tmp_path):
    s = store(tmp_path)
    c = {"1": clause("1", ["A shall."]), "2": clause("2", ["The reader shall send a request.", "It may log."])}
    assert open_details(s, c, "plan", "outline") == [("clause", "1", open_items(s, c, "plan", "outline")[0]),
                                                      ("clause", "2", open_items(s, c, "plan", "outline")[1])]
    s.add(req())
    kinds = [(k, t) for k, t, _ in open_details(s, c, "analyse", "2")]
    assert kinds == [("sentence", "It may log."), ("source", "R-0001")]
    assert [x for _, _, x in open_details(s, c, "analyse", "2")] == open_items(s, c, "analyse", "2")
    s.add(item(1))
    assert open_details(s, c, "design", "R-0001#1")[0][:2] == ("item", "CI-0001")
    s.add(fs("FS-0001", ["2"]))
    s.add(case(1, "CI-0001"))
    assert open_details(s, c, "review", "FS-0001")[0][:2] == ("case", "TC-0001")
