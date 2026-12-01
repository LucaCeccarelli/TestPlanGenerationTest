import json
import re

import pytest

from planharness.models import Gap, Requirement, TestCase
from planharness.store import Store


def req(i):
    return Requirement(id=i, clause_id="1", name="n", text="t", modality="shall", conditions=[],
                       applies_when=[], source_quote="q", role=None)


def case(**kw):
    d = dict(id="TC-0001", coverage_item_id="CI-0001", source_id="R-0001", kind="nominal", priority="high",
             objective="o", preconditions=[], inputs=[], steps=[], expected_result="e", pass_criteria="p",
             ics_selection=[], review="pending", defect=None, rejections=0)
    return TestCase(**{**d, **kw})


def test_replay_restores_state(tmp_path):
    p = str(tmp_path / "j.jsonl")
    s = Store.open(p)
    s.add(Gap(target=None, clause_id="1", stage="extract", reason="r"))
    s.event("unit_done", phase="analyse", unit="1")
    t = Store.open(p)
    assert len(t.gaps) == 1 and t.done("analyse", "1") and not t.done("analyse", "2")


def test_same_id_replaces(tmp_path):
    p = str(tmp_path / "j.jsonl")
    s = Store.open(p)
    s.add(case())
    s.add(case(review="accepted"))
    for x in (s, Store.open(p)):
        assert len(x.test_cases) == 1 and x.test_cases["TC-0001"].review == "accepted"


def test_truncated_last_line_is_ignored(tmp_path):
    p = tmp_path / "j.jsonl"
    s = Store.open(str(p))
    s.event("phase_done", phase="plan")
    p.write_text(p.read_text() + '{"type": "Gap", "data": {"targ')
    assert Store.open(str(p)).done("plan")


def test_invalid_line_in_the_middle_raises(tmp_path):
    p = tmp_path / "j.jsonl"
    s = Store.open(str(p))
    s.event("phase_done", phase="plan")
    p.write_text("not json\n" + p.read_text())
    with pytest.raises(ValueError):
        Store.open(str(p))


def test_next_id_counts_existing(tmp_path):
    s = Store.open(str(tmp_path / "j.jsonl"))
    assert s.next_id("R") == "R-0001"
    s.add(req("R-0001"))
    s.add(req("R-0002"))
    assert s.next_id("R") == "R-0003" and s.next_id("TCOND") == "TCOND-0001"


def test_roles_excluded_source_and_phase_done(tmp_path):
    p = str(tmp_path / "j.jsonl")
    s = Store.open(p)
    s.event("role", name="reader", description="d")
    s.event("exclude", clause_id="3", reason="informative")
    s.add(req("R-0001"))
    s.event("phase_done", phase="analyse")
    t = Store.open(p)
    assert t.roles == {"reader": "d"} and t.excluded == {"3": "informative"}
    assert t.source("R-0001").id == "R-0001" and t.done("analyse", "any") and len(t.events) == 3
    with pytest.raises(KeyError):
        t.source("O-0001")


def test_append_after_truncated_tail_survives_reopen(tmp_path):
    p = tmp_path / "j.jsonl"
    s = Store.open(str(p))
    s.event("unit_done", phase="analyse", unit="1")
    p.write_text(p.read_text() + '{"type": "Gap", "data": {"targ')
    t = Store.open(str(p))
    t.event("phase_done", phase="plan")
    u = Store.open(str(p))
    assert u.done("plan") and u.done("analyse", "1") and len(u.events) == 2


def test_event_data_cannot_override_type(tmp_path):
    s = Store.open(str(tmp_path / "j.jsonl"))
    with pytest.raises(ValueError):
        s.event("x", type="Gap")
    with pytest.raises(ValueError):
        s.event("x", ts="now")
    assert s.events == []


def test_every_entry_has_a_utc_timestamp_and_old_entries_replay(tmp_path):
    p = tmp_path / "j.jsonl"
    p.write_text('{"type": "event", "kind": "phase_done", "phase": "plan"}\n')  # a journal from before timestamps
    s = Store.open(str(p))
    assert s.first_ts is None and s.done("plan")
    s.add(req("R-0001"))
    s.event("restart")
    lines = [json.loads(x) for x in p.read_text().splitlines()]
    assert "ts" not in lines[0]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", x["ts"]) for x in lines[1:])
    t = Store.open(str(p))
    assert t.first_ts == lines[1]["ts"] and t.last_ts == lines[2]["ts"]
    assert t.restarts == [(lines[1]["ts"], lines[2]["ts"])]


def test_valid_last_line_without_newline_gets_one(tmp_path):
    p = tmp_path / "j.jsonl"
    p.write_text('{"type": "event", "kind": "phase_done", "phase": "plan"}')  # cut just before its newline
    Store.open(str(p)).event("phase_done", phase="analyse")
    u = Store.open(str(p))
    assert u.done("plan") and u.done("analyse") and len(u.events) == 2
