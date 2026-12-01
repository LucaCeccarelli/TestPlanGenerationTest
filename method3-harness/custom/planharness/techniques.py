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
    elif technique == "requirement":
        if "violations" in p:  # optional: the ways the requirement can be violated, one item each
            strs("violations")
    elif technique == "relation":
        for k in ("related", "rule"):
            if not isinstance(p.get(k), str) or not p[k].strip():
                errs.append(f"'{k}' must be a non-empty string")
    elif technique == "scenario":
        if not isinstance(p.get("main"), str) or not p["main"].strip():
            errs.append("'main' must be a non-empty string")
        strs("alternatives")
    return errs


def _draft(check: Check, purpose: str, invalid: bool = False) -> Draft:
    """Kind and group follow from the check (X.291 10.2.1); `invalid` marks a consistency check on bad input."""
    if check == "inopportune":
        return (check, "negative", "inopportune_behaviour", purpose)
    if invalid or check in ("value_invalid", "encoding_invalid", "boundary_outside", "negative", "condition_false"):
        return (check, "boundary" if check.startswith("boundary") else "negative", "invalid_behaviour", purpose)
    return (check, "boundary" if check.startswith("boundary") else "nominal", "valid_behaviour", purpose)


def enumerate_items(condition: TestCondition, source: Requirement | TestObject) -> list[Draft]:
    """One variation per item (X.291 10.3.2). What an item asks depends on the side of the source (X.291: the
    tester controls what the implementation receives and observes what it produces):
    - received: a valid value is accepted, an invalid one is detected;
    - produced or internal: the output is inspected against each class, bound and rule. Nothing invalid can be
      injected into the producer, so it gets no invalid-behaviour item: what a receiver must do with invalid
      data is tested from the sources recorded as received by that role."""
    p, name = condition.parameters, source.name or source.text
    received = source.direction == "received"
    out: list[Draft] = []

    def valid(check: Check, on_input: str, on_output: str) -> None:
        out.append(_draft(check, f"Check that {name} {on_input}." if received else
                          f"Verify that {name}, as produced by the implementation, {on_output}."))

    def invalid(check: Check, what: str, consistency: bool = False) -> None:
        if received:
            out.append(_draft(check, f"Check that the implementation detects {name} {what}.", consistency))

    match condition.technique:
        case "equivalence_partitioning":  # 29119-4:2015 5.2.1
            for v in p["valid"]:
                valid("value_valid", f"accepts a value in the valid partition {v}", f"takes a value in the valid partition {v}")
            for v in p["invalid"]:
                if not received and not p["valid"]:  # the only class given: the output must stay out of it
                    valid("value_valid", "", f"never takes a value in the invalid partition {v}")
                invalid("value_invalid", f"with a value in the invalid partition {v}")
        case "boundary_value_analysis":  # 29119-4:2015 5.2.3, two-value
            for bound, check in (("min", "boundary_min"), ("max", "boundary_max")):
                if p.get(bound) is not None:
                    valid(check, f"accepts the {bound} boundary {p[bound]}", f"respects the {bound} boundary {p[bound]}")
                    invalid("boundary_outside", f"with the value just outside the {bound} boundary {p[bound]}")
        case "syntax":  # 29119-4:2015 5.2.4
            for v in p["alternatives"]:
                valid("encoding_valid", f"accepts the alternative {v}", f"is well formed in the alternative {v}")
            for v in p["rules"]:
                if not received:  # a rule is checked on the output; on input, its violation is what is tested
                    valid("encoding_valid", "", f"satisfies the rule {v}")
                invalid("encoding_invalid", f"that violates the rule {v}")
        case "relation":  # a property that holds between two objects (the `consistency` check of the plan format)
            valid("consistency", f"is accepted when, with {p['related']}, this holds: {p['rule']}",
                  f"satisfies, with {p['related']}: {p['rule']}")
            invalid("consistency", f"when, with {p['related']}, this does not hold: {p['rule']}", True)
        case "decision_table":  # 29119-4:2015 5.2.6
            out.append(_draft("condition_true", f"Check {name} when all conditions hold: {'; '.join(p['conditions'])}."))
            out += [_draft("condition_false", f"Check {name} when only the condition {c} does not hold.") for c in p["conditions"]]
        case "state_transition":  # 29119-4:2015 5.2.8, 0-switch
            out += [_draft("nominal", f"Check that {name} performs the valid transition {v}.") for v in p["valid_transitions"]]
            out += [_draft("inopportune", f"Check that {name} handles the invalid event {v}.") for v in p["invalid_events"]]
        case "scenario":  # 29119-4:2015 5.2.9
            out.append(_draft("nominal", f"Check {name} in the main scenario {p['main']}."))
            out += [_draft("negative", f"Check {name} in the alternative scenario {v}.") for v in p["alternatives"]]
        case "requirement":  # X.291 10.3.5
            # the full statement, not the short name: the designer must know what "met" means
            what = f"{name}: {source.text.rstrip('.')}" if isinstance(source, Requirement) and source.name else name
            out.append(_draft("nominal", f"Check that this is met: {what}."))
            # Only what the implementation receives can be made wrong by the tester, and a permission (may)
            # cannot be violated. One item per stated way of violating it (X.291 10.3.2), else one in general.
            if received and getattr(source, "modality", "shall") != "may":
                ways = p.get("violations") or []
                out += [_draft("negative", f"Check that this violation is detected: {v} (of {what}).") for v in ways]
                if not ways:
                    out.append(_draft("negative", f"Check that a violation of this is detected: {what}."))
    return out


def coverage(items: list[CoverageItem], cases: list[TestCase]) -> tuple[int, int, int]:
    """(covered, identified, infeasible), 29119-4:2015 6.1."""
    used = {c.coverage_item_id for c in cases if c.review != "rejected"}
    return (sum(i.feasible and i.id in used for i in items), len(items), sum(not i.feasible for i in items))
