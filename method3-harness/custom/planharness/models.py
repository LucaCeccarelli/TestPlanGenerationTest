from typing import Literal

from pydantic import BaseModel, ConfigDict

Modality = Literal["shall", "shall_not", "should", "should_not", "may"]
Presence = Literal["mandatory", "optional", "conditional", "unspecified"]
ObjectKind = Literal["field", "structure", "message", "parameter", "value", "behaviour"]
Direction = Literal["received", "produced", "internal"]
Kind = Literal["nominal", "negative", "boundary"]
Group = Literal["capability", "valid_behaviour", "invalid_behaviour", "inopportune_behaviour"]
Check = Literal["presence", "absence", "encoding_valid", "encoding_invalid", "value_valid", "value_invalid",
                "boundary_min", "boundary_max", "boundary_outside", "consistency", "condition_true",
                "condition_false", "nominal", "negative", "boundary", "capability", "inopportune", "reference"]
Technique = Literal["equivalence_partitioning", "boundary_value_analysis", "syntax", "decision_table",
                    "state_transition", "scenario", "requirement", "relation"]
Priority = Literal["high", "medium", "low"]
Stage = Literal["extract", "model", "generate"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Clause(Record):
    id: str
    title: str
    text: str
    normative: bool
    sentences: list[str]


class FeatureSet(Record):
    id: str
    objective: str
    priority: Priority
    techniques: list[Technique]
    completion_criterion: str
    clause_ids: list[str]


class Requirement(Record):
    id: str
    clause_id: str
    name: str
    text: str
    modality: Modality
    conditions: list[str]
    applies_when: list[str]
    source_quote: str
    role: str | None
    # Viewpoint of `role` (X.291: the tester observes what the implementation produces and controls what it
    # receives). The default keeps journals written before this field existed loadable.
    direction: Direction = "received"


class TestObject(Record):
    __test__ = False  # not a pytest class
    id: str
    clause_id: str
    name: str
    kind: ObjectKind
    direction: Direction
    presence: Presence
    condition: str | None
    type: str | None
    value_domain: str | None
    size: str | None
    relations: list[str]
    applies_when: list[str]
    source_quote: str
    origin: str
    role: str | None


class ICSItem(Record):
    id: str
    source_id: str
    role: str | None
    feature: str
    kind: Literal["support", "value"]
    status: Literal["o", "o.n", "c"]
    group: str | None
    condition: str | None
    depends_on: str | None


class TestCondition(Record):
    __test__ = False
    id: str
    source_id: str
    description: str
    priority: Priority
    technique: Technique
    parameters: dict


class CoverageItem(Record):
    id: str
    source_id: str
    clause_id: str
    test_condition_id: str | None
    ics_item_id: str | None
    purpose: str
    priority: Priority
    check: Check
    kind: Kind
    group: Group
    feasible: bool
    infeasible_reason: str | None


class TestCase(Record):
    __test__ = False
    id: str
    coverage_item_id: str
    source_id: str
    kind: Kind
    priority: Priority
    objective: str
    preconditions: list[str]
    inputs: list[str]
    steps: list[str]
    expected_result: str
    pass_criteria: str
    ics_selection: list[str]
    review: Literal["pending", "accepted", "rejected"]
    defect: str | None
    rejections: int


class Gap(Record):
    target: str | None
    clause_id: str
    stage: Stage
    reason: str
