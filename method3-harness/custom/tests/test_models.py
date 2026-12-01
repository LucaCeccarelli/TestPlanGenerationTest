from typing import get_args

import pytest
from pydantic import ValidationError

from planharness.models import (
    Check, Clause, CoverageItem, FeatureSet, Gap, ICSItem, Requirement, TestCase, TestCondition, TestObject,
)


def test_vocabularies_match_the_plan_format():
    assert set(get_args(Check)) == {"presence", "absence", "encoding_valid", "encoding_invalid", "value_valid",
        "value_invalid", "boundary_min", "boundary_max", "boundary_outside", "consistency", "condition_true",
        "condition_false", "nominal", "negative", "boundary", "capability", "inopportune", "reference"}


def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        Gap(target=None, clause_id="1", stage="extract", reason="r", extra=1)


def test_each_record_builds():
    Clause(id="1", title="t", text="x", normative=True, sentences=["x"])
    FeatureSet(id="F1", objective="o", priority="high", techniques=["scenario"], completion_criterion="c",
               clause_ids=["1"])
    Requirement(id="R1", clause_id="1", name="n", text="t", modality="shall", conditions=[], applies_when=[],
                source_quote="q", role=None)
    TestObject(id="O1", clause_id="1", name="n", kind="field", direction="received", presence="mandatory",
               condition=None, type=None, value_domain=None, size=None, relations=[], applies_when=[],
               source_quote="q", origin="stated", role=None)
    ICSItem(id="I1", source_id="F1", role=None, feature="f", kind="support", status="o", group=None,
            condition=None, depends_on=None)
    TestCondition(id="C1", source_id="F1", description="d", priority="low", technique="syntax", parameters={})
    CoverageItem(id="V1", source_id="F1", clause_id="1", test_condition_id=None, ics_item_id=None, purpose="p",
                 priority="medium", check="presence", kind="nominal", group="capability", feasible=True,
                 infeasible_reason=None)
    TestCase(id="T1", coverage_item_id="V1", source_id="F1", kind="nominal", priority="high", objective="o",
             preconditions=[], inputs=[], steps=[], expected_result="e", pass_criteria="p", ics_selection=[],
             review="pending", defect=None, rejections=0)
