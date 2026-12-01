import pytest

from planharness.ics import derive_item, ics_drafts, selection
from planharness.models import Clause, ICSItem, Requirement, TestObject
from planharness.store import Store

NORMATIVE = Clause(id="2", title="t", text="x", normative=True, sentences=[])
INFORMATIVE = NORMATIVE.model_copy(update={"id": "A", "normative": False})
ITEM = ICSItem(id="ICS-0001", source_id="O-0001", role=None, feature="f", kind="support", status="o",
               group=None, condition=None, depends_on=None)


def obj(**o):
    base = dict(id="O-0001", clause_id="2", name="field x", kind="field", direction="received",
                presence="optional", condition=None, type=None, value_domain=None, size=None, relations=[],
                applies_when=[], source_quote="q", origin="stated", role="mDL")
    return TestObject(**{**base, **o})


def req(**o):
    base = dict(id="R-0001", clause_id="2", name="log", text="The device may log errors.", modality="may",
                conditions=[], applies_when=[], source_quote="q", role="reader")
    return Requirement(**{**base, **o})


def test_optional_object_gets_an_item():
    i = derive_item(obj(presence="optional"), NORMATIVE, "ICS-0001")
    assert (i.kind, i.status, i.feature, i.role) == ("support", "o", "field x is present", "mDL")
    assert (i.group, i.depends_on, i.source_id) == (None, None, "O-0001")


def test_behaviour_feature_is_supported():
    assert derive_item(obj(kind="behaviour"), NORMATIVE, "ICS-0001").feature == "field x is supported"


def test_conditional_object_keeps_its_condition():
    i = derive_item(obj(presence="conditional", condition="if NFC is used"), NORMATIVE, "ICS-0001")
    assert (i.status, i.condition) == ("c", "if NFC is used")


@pytest.mark.parametrize("modality", ["may", "should", "should_not"])
def test_option_granting_requirement_gets_an_item(modality):
    i = derive_item(req(modality=modality), NORMATIVE, "ICS-0001")
    assert (i.status, i.kind, i.feature, i.role, i.condition) == ("o", "support", "The device may log errors.",
                                                                  "reader", None)


@pytest.mark.parametrize("source", [obj(presence="mandatory"), obj(presence="unspecified"),
                                    req(modality="shall"), req(modality="shall_not")])
def test_no_choice_no_item(source):
    assert derive_item(source, NORMATIVE, "ICS-0001") is None


def test_informative_clause_gives_no_item():
    assert derive_item(obj(presence="optional"), INFORMATIVE, "ICS-0001") is None


def test_what_the_ics_drives():  # X.291 10.4 a
    assert [d[0] for d in ics_drafts(obj(presence="mandatory"), None)] == ["presence"]
    assert [d[0] for d in ics_drafts(obj(presence="optional"), ITEM)] == ["capability", "absence"]
    assert [d[0] for d in ics_drafts(req(modality="may"), ITEM)] == ["capability"]
    assert ics_drafts(req(modality="shall"), None) == []
    assert ics_drafts(obj(presence="optional"), None) == []


def test_draft_kinds_groups_and_purposes():
    cap, absent = ics_drafts(obj(presence="optional"), ITEM)
    assert cap == ("capability", "nominal", "capability", "Verify that field x is present.")
    # an optional element left out is conforming: the item is not an invalid-behaviour one
    assert absent == ("absence", "nominal", "valid_behaviour",
                      "Verify that the implementation accepts input without field x.")
    assert "when the supplier declares it not supported" in ics_drafts(obj(direction="produced"), ITEM)[1][3]
    assert ics_drafts(obj(presence="mandatory"), None)[0] == (
        "presence", "nominal", "valid_behaviour", "Verify that field x is present.")
    assert ics_drafts(req(), ITEM)[0][3] == "Verify that the implementation supports: The device may log errors."


def test_selection_follows_depends_on(tmp_path):
    s = Store.open(str(tmp_path / "j.jsonl"))
    s.add(obj(id="O-0001"))
    s.add(obj(id="O-0002"))
    a = ITEM
    b = ITEM.model_copy(update={"id": "ICS-0002", "source_id": "O-0002", "depends_on": "ICS-0001"})
    s.add(a)
    s.add(b)
    assert selection("O-0002", s) == ["ICS-0002", "ICS-0001"]
    assert selection("O-0001", s) == ["ICS-0001"]
    assert selection("O-0003", s) == []


def test_selection_survives_a_cycle(tmp_path):
    s = Store.open(str(tmp_path / "j.jsonl"))
    s.add(ITEM.model_copy(update={"depends_on": "ICS-0002"}))
    s.add(ITEM.model_copy(update={"id": "ICS-0002", "source_id": "O-0002", "depends_on": "ICS-0001"}))
    assert selection("O-0001", s) == ["ICS-0001", "ICS-0002"]


def test_each_stated_attribute_gives_a_conformity_item():
    full = dict(presence="mandatory", type="tstr", value_domain="A to Z", size="1 to 8 characters")
    d = ics_drafts(obj(direction="produced", **full), None)
    assert [(x[0], x[1], x[2]) for x in d] == [
        ("presence", "nominal", "valid_behaviour"), ("encoding_valid", "nominal", "valid_behaviour"),
        ("value_valid", "nominal", "valid_behaviour"), ("boundary", "boundary", "valid_behaviour")]
    assert d[1][3] == "Verify that field x, as produced by the implementation, is encoded as: tstr."
    assert ics_drafts(obj(**full), None)[2][3] == \
        "Verify that the implementation accepts field x with a value in: A to Z."
    assert [x[0] for x in ics_drafts(obj(presence="unspecified", type=" "), None)] == []  # nothing stated
