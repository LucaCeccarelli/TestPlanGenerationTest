"""Technique rules: a test condition names a technique; the items it yields are enumerated here."""
from planharness.models import Check, CoverageItem, Group, Kind, Requirement, TestCase, TestCondition, TestObject, \
    Technique

Draft = tuple[Check, Kind, Group, str]  # check, kind, group, purpose

_LISTS = {
    "equivalence_partitioning": ("valid", "invalid"),
    "syntax": ("alternatives", "rules"),
    "state_transition": ("valid_transitions", "invalid_events"),
}


def parameter_errors(technique: Technique, parameters: dict) -> list[str]:
    p, errs = parameters, []

    def strs(key):
        v = p.get(key)
        if not isinstance(v, list) or not all(isinstance(s, str) for s in v):
            errs.append(f"'{key}' must be a list of strings")
            return []
        return v

    if technique in _LISTS:  # a condition that yields no coverage item tests nothing (29119-4:2015 6.1)
        got = [strs(k) for k in _LISTS[technique]]
        if not errs and not any(got):
            errs.append(f"at least one entry in '{_LISTS[technique][0]}' or '{_LISTS[technique][1]}' is required")
    elif technique == "boundary_value_analysis":
        for k in ("min", "max"):
            if p.get(k) is not None and not isinstance(p[k], str):
                errs.append(f"'{k}' must be a string or null")
        if not errs and p.get("min") is None and p.get("max") is None:
            errs.append("at least one of 'min' and 'max' is required")
    elif technique == "decision_table":
        if not strs("conditions") and not errs:
            errs.append("at least one condition is required")
    elif technique == "scenario":
        if not isinstance(p.get("main"), str) or not p["main"].strip():
            errs.append("'main' must be a non-empty string")
        strs("alternatives")
    return errs


def _kind(check: Check) -> Kind:
    if check.startswith("boundary"):
        return "boundary"
    if check in ("value_invalid", "encoding_invalid", "negative", "condition_false", "inopportune"):
        return "negative"
    return "nominal"


def _group(check: Check) -> Group:
    if check == "inopportune":
        return "inopportune_behaviour"
    if check in ("value_invalid", "encoding_invalid", "boundary_outside", "negative", "condition_false"):
        return "invalid_behaviour"
    return "valid_behaviour"


def enumerate_items(condition: TestCondition, source: Requirement | TestObject) -> list[Draft]:
    p, name = condition.parameters, source.name or source.text
    # (check, purpose) pairs; kind and group follow from the check (X.291 10.2.1), one variation each (10.3.2)
    rows: list[tuple[Check, str]] = []
    match condition.technique:
        case "equivalence_partitioning":  # 29119-4:2015 5.2.1
            rows = [("value_valid", f"Check that {name} accepts a value in the valid partition {v}.") for v in p["valid"]]
            rows += [("value_invalid", f"Check that {name} rejects a value in the invalid partition {v}.") for v in p["invalid"]]
        case "boundary_value_analysis":  # 29119-4:2015 5.2.3, two-value
            for bound, check in (("min", "boundary_min"), ("max", "boundary_max")):
                if p.get(bound) is not None:
                    rows.append((check, f"Check that {name} accepts the {bound} boundary {p[bound]}."))
                    rows.append(("boundary_outside", f"Check that {name} rejects the value just outside the {bound} boundary {p[bound]}."))
        case "syntax":  # 29119-4:2015 5.2.4
            rows = [("encoding_valid", f"Check that {name} accepts the alternative {v}.") for v in p["alternatives"]]
            rows += [("encoding_invalid", f"Check that {name} rejects a violation of the rule {v}.") for v in p["rules"]]
        case "decision_table":  # 29119-4:2015 5.2.6
            rows = [("condition_true", f"Check {name} when all conditions hold: {'; '.join(p['conditions'])}.")]
            rows += [("condition_false", f"Check {name} when only the condition {c} does not hold.") for c in p["conditions"]]
        case "state_transition":  # 29119-4:2015 5.2.8, 0-switch
            rows = [("nominal", f"Check that {name} performs the valid transition {v}.") for v in p["valid_transitions"]]
            rows += [("inopportune", f"Check that {name} handles the invalid event {v}.") for v in p["invalid_events"]]
        case "scenario":  # 29119-4:2015 5.2.9
            rows = [("nominal", f"Check {name} in the main scenario {p['main']}.")]
            rows += [("negative", f"Check {name} in the alternative scenario {v}.") for v in p["alternatives"]]
        case "requirement":  # X.291 10.3.5
            rows = [("nominal", f"Check that {name} is met."), ("negative", f"Check that a violation of {name} is detected.")]
    return [(c, _kind(c), _group(c), purpose) for c, purpose in rows]


def coverage(items: list[CoverageItem], cases: list[TestCase]) -> tuple[int, int, int]:
    """(covered, identified, infeasible), 29119-4:2015 6.1."""
    used = {c.coverage_item_id for c in cases if c.review != "rejected"}
    return (sum(i.feasible and i.id in used for i in items), len(items), sum(not i.feasible for i in items))
