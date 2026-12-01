"""The tools each agent calls. Every handler validates its arguments, refuses with a message that says what to
change, logs a `tool` event and never raises; a model writes into the store only through these."""
from dataclasses import dataclass
from typing import Callable, Literal, get_args

from . import models as m
from .gates import batch_items, open_items, review_sample
from .ics import derive_item, ics_drafts, selection
from .ingest import find_quote
from .models import Clause, CoverageItem, Gap, ICSItem, Requirement, TestCase, TestCondition, TestObject
from .providers import Tool, ToolResult
from .store import Store
from .techniques import enumerate_items, parameter_errors

Agent = Literal["planner", "analyst", "designer", "reviewer"]
MAX_LISTED = 20  # open items shown by a refused finish_unit
MAX_HITS = 10
_PHASE = {"planner": "plan", "analyst": "analyse", "designer": "design", "reviewer": "review"}
_MODALITY_PRIORITY = {"shall": "high", "shall_not": "high", "should": "medium", "should_not": "medium", "may": "low"}
_PRESENCE_PRIORITY = {"mandatory": "high", "optional": "medium", "conditional": "medium", "unspecified": "low"}


class Refuse(Exception):
    """Raised inside a handler; the wrapper turns it into an error result."""


@dataclass
class Ctx:
    agent: str
    store: Store
    clauses: dict[str, Clause]  # the whole document: what read_clause and search_standard see
    unit: str
    scope: dict[str, Clause]  # the clauses selected for the run: what the plan covers and the gates check


# ---- schemas -----------------------------------------------------------------------------------------------
STR = {"type": "string"}
NSTR = {"type": ["string", "null"]}
STRS = {"type": "array", "items": STR}


def _enum(literal) -> dict:
    return {"type": "string", "enum": list(get_args(literal))}


def _schema(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _type_ok(value, t: str) -> bool:
    return {"string": isinstance(value, str), "null": value is None, "array": isinstance(value, list),
            "object": isinstance(value, dict)}[t]


def _field_error(name: str, spec: dict, value) -> str | None:
    types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
    if not any(_type_ok(value, t) for t in types):
        return f"field '{name}' must be of type {' or '.join(types)}"
    if "enum" in spec and value not in spec["enum"]:
        return f"field '{name}' must be one of: {', '.join(spec['enum'])}"
    if isinstance(value, list) and "items" in spec:
        for v in value:
            e = _field_error(f"{name}[]", spec["items"], v)
            if e:
                return e
    return None


def _validate(schema: dict, args) -> None:
    if not isinstance(args, dict):
        raise Refuse("The arguments must be a JSON object.")
    props = schema["properties"]
    errors = [f"unknown field '{k}' (fields: {', '.join(props)})" for k in args if k not in props]
    errors += [f"field '{k}' is missing (give null if the clause does not state it)"
               for k in props if k not in args]
    errors += [e for k, spec in props.items() if k in args for e in [_field_error(k, spec, args[k])] if e]
    if errors:
        raise Refuse("Refused: " + "; ".join(errors) + ".")


def _filled(a: dict, *fields: str) -> None:
    for f in fields:
        v = a[f]
        if not v or (isinstance(v, str) and not v.strip()):
            raise Refuse(f"Refused: field '{f}' must not be empty.")


# ---- lookups -----------------------------------------------------------------------------------------------
def _source(c: Ctx, id: str, what: str = "source_id"):
    if id not in c.store.requirements and id not in c.store.objects:
        raise Refuse(f"Refused: {what} '{id}' is not a recorded requirement or object.")
    return c.store.source(id)


def _support_item(store: Store, source_id: str) -> ICSItem | None:
    return next((i for i in store.ics.values() if i.source_id == source_id and i.kind == "support"), None)


def _unit_clause(c: Ctx) -> Clause:
    if c.unit not in c.clauses:
        raise Refuse(f"Refused: unit '{c.unit}' is not a clause.")
    return c.clauses[c.unit]


def _batch(c: Ctx, id: str) -> CoverageItem:
    try:
        items = batch_items(c.store, c.unit)
    except ValueError:
        items = []
    item = next((i for i in items if i.id == id), None)
    if item is None:
        raise Refuse(f"Refused: coverage_item_id '{id}' is not one of this unit's items: "
                     f"{', '.join(i.id for i in items) or 'none'}.")
    return item


def _case(c: Ctx, id: str) -> TestCase:
    t = c.store.test_cases.get(id)
    sample = [s.id for s in review_sample(c.store, c.unit)] if c.unit in c.store.feature_sets else []
    if t is None or id not in sample:  # only the sample is judged, so every rejection is followed up
        raise Refuse(f"Refused: test case '{id}' is not in this unit's sample of cases to review: "
                     f"{', '.join(sample) or 'none'}.")
    if t.review != "pending":
        raise Refuse(f"Refused: test case {id} is already {t.review}.")
    return t


def _feature_set_of(store: Store, clause_id: str):
    return next((f for f in store.feature_sets.values() if clause_id in f.clause_ids), None)


def _priority(source) -> str:
    return _MODALITY_PRIORITY[source.modality] if isinstance(source, Requirement) else _PRESENCE_PRIORITY[source.presence]


def _ok(text: str) -> ToolResult:
    return ToolResult(text)


# ---- shared tools ------------------------------------------------------------------------------------------
def read_clause(c: Ctx, a: dict) -> ToolResult:
    if a["clause_id"] not in c.clauses:
        raise Refuse(f"Refused: clause_id '{a['clause_id']}' is unknown. Known ids: {', '.join(c.clauses)}.")
    return _ok(c.clauses[a["clause_id"]].text)


def search_standard(c: Ctx, a: dict) -> ToolResult:
    _filled(a, "text")
    needle = a["text"].lower()
    hits = [f"{k.id}: {line}" for k in c.clauses.values() for line in k.text.splitlines() if needle in line.lower()]
    return _ok("\n".join(hits[:MAX_HITS]) if hits else f"no match for '{a['text']}'")


def _gap_clause(c: Ctx, target: str | None) -> str:
    store = c.store
    if c.agent == "planner":
        return ""
    if c.agent == "analyst":
        return c.unit
    if target is None:
        sid = c.unit.rsplit("#", 1)[0]  # a designer unit is "<source id>#<n>"; a reviewer unit has no clause
        return store.source(sid).clause_id if c.agent == "designer" and sid in store.requirements.keys() | store.objects.keys() else ""
    if target in store.coverage_items:
        return store.coverage_items[target].clause_id
    if target in store.test_cases:
        return store.source(store.test_cases[target].source_id).clause_id
    return store.source(target).clause_id


def record_gap(c: Ctx, a: dict) -> ToolResult:
    _filled(a, "reason")
    t = a["target"]
    if c.agent == "planner" and t in c.clauses:  # a gap about a clause: the clause is its place, not its target
        c.store.add(Gap(target=None, clause_id=t, stage="extract", reason=a["reason"]))
        return _ok(f"gap recorded ({len(c.store.gaps)} in total)")
    if t is not None and not any(t in d for d in (c.store.requirements, c.store.objects, c.store.coverage_items,
                                                  c.store.test_cases)):
        raise Refuse(f"Refused: target '{t}' is not a recorded source, coverage item or test case; use null for a "
                     "gap with no target.")
    stage = "extract" if c.agent == "planner" or (c.agent == "analyst" and t is None) else \
        "model" if c.agent == "analyst" else "generate"
    c.store.add(Gap(target=t, clause_id=_gap_clause(c, t), stage=stage, reason=a["reason"]))
    return _ok(f"gap recorded ({len(c.store.gaps)} in total)")


def finish_unit(c: Ctx, a: dict) -> ToolResult:
    lines = open_items(c.store, c.scope, _PHASE[c.agent], c.unit)
    if not lines:
        return ToolResult("unit complete", ends_session=True)
    more = len(lines) - MAX_LISTED
    tail = [f"... and {more} more."] if more > 0 else []
    raise Refuse("\n".join([f"Not finished: {len(lines)} items are open.", *lines[:MAX_LISTED], *tail]))


# ---- planner -----------------------------------------------------------------------------------------------
def declare_role(c: Ctx, a: dict) -> ToolResult:
    _filled(a, "name")
    c.store.event("role", name=a["name"], description=a["description"])
    return _ok(f"role '{a['name']}' declared")


def define_feature_set(c: Ctx, a: dict) -> ToolResult:
    _filled(a, "objective", "techniques", "completion_criterion", "clause_ids")
    for cid in a["clause_ids"]:
        if cid not in c.scope:
            raise Refuse(f"Refused: clause_ids has clause '{cid}', which is not in the outline of this run.")
        if cid in c.store.excluded:
            raise Refuse(f"Refused: clause '{cid}' is excluded; leave it out of clause_ids.")
        if _feature_set_of(c.store, cid):
            raise Refuse(f"Refused: clause '{cid}' is already in feature set "
                         f"{_feature_set_of(c.store, cid).id}; keep it in exactly one.")
    if len(set(a["clause_ids"])) < len(a["clause_ids"]):
        raise Refuse("Refused: clause_ids lists a clause twice.")
    fs = m.FeatureSet(id=c.store.next_id("FS"), **a)
    c.store.add(fs)
    return _ok(f"feature set {fs.id} defined with {len(fs.clause_ids)} clauses")


def exclude_clause(c: Ctx, a: dict) -> ToolResult:
    _filled(a, "reason")
    if a["clause_id"] not in c.scope:
        raise Refuse(f"Refused: clause_id '{a['clause_id']}' is not in the outline of this run.")
    if _feature_set_of(c.store, a["clause_id"]):
        raise Refuse(f"Refused: clause '{a['clause_id']}' is already in a feature set.")
    c.store.event("exclude", clause_id=a["clause_id"], reason=a["reason"])
    return _ok(f"clause '{a['clause_id']}' excluded")


# ---- analyst -----------------------------------------------------------------------------------------------
def _ws(s: str) -> str:
    return " ".join(s.split())


def _record(c: Ctx, a: dict, cls: type[Requirement] | type[TestObject], prefix: str) -> ToolResult:
    store, clause = c.store, _unit_clause(c)
    _filled(a, "source_quote")
    quote, is_object = _ws(a["source_quote"]), cls is TestObject
    if not find_quote(clause.text, quote):
        raise Refuse(f"Refused: field 'source_quote' is not verbatim in clause '{c.unit}' (whitespace aside). "
                     "Copy the words from the clause text; use read_clause to see it.")
    # 29119-2 TD2: a test basis item rests on a statement of the clause, not on a stray word
    named = is_object and _ws(a["name"]) and _ws(a["name"]).casefold() in quote.casefold()
    if len(quote.split()) < 3 and not named:
        raise Refuse("Refused: field 'source_quote' is verbatim but too short: it must be at least three words of "
                     "the clause" + (", or contain the object's name" if is_object else "") +
                     ". Quote the whole phrase or sentence.")
    if a["role"] is not None and a["role"] not in store.roles:
        raise Refuse(f"Refused: field 'role' must be null or a declared role: {', '.join(store.roles) or 'none declared'}.")
    # One sentence can state several requirements, so a requirement is a duplicate only when its quote
    # AND its text are the same; an object, when its quote and its name are.
    field = "name" if is_object else "text"
    same = next((r for r in getattr(store, "objects" if is_object else "requirements").values()
                 if r.clause_id == c.unit and _ws(r.source_quote) == quote
                 and _ws(getattr(r, field)).casefold() == _ws(a[field]).casefold()), None)
    if same:
        raise Refuse(f"Refused: this is already recorded as {same.id} (same clause, same quote, same {field}). "
                     "Do not record it again." + ("" if is_object else " If the sentence states another requirement, "
                     "record it with its own text."))
    rec = cls(id=store.next_id(prefix), clause_id=c.unit, **a)
    item = derive_item(rec, clause, store.next_id("ICS"))
    if item:
        _asked_of(store, rec.role)
    store.add(rec)
    if item:
        store.add(item)
    drafts = ics_drafts(rec, item)
    for check, kind, group, purpose in drafts:
        store.add(CoverageItem(id=store.next_id("CI"), source_id=rec.id, clause_id=c.unit, test_condition_id=None,
                               ics_item_id=item.id if item else None, purpose=purpose, priority=_priority(rec),
                               check=check, kind=kind, group=group, feasible=True, infeasible_reason=None))
    return _ok(f"{rec.id} recorded; {int(item is not None)} ICS item and {len(drafts)} coverage items derived")


def _asked_of(store: Store, role: str | None) -> None:
    """An ICS item is a question put to the supplier of one kind of implementation (9646-7)."""
    if role is None and store.roles:
        raise Refuse("Refused: this source leaves a choice to the implementation, so it gives an ICS item, and an ICS "
                     "item is asked of one role. Give in 'role' the declared role that makes the choice: "
                     f"{', '.join(store.roles)}.")


def record_requirement(c: Ctx, a: dict) -> ToolResult:
    return _record(c, a, Requirement, "R")


def record_object(c: Ctx, a: dict) -> ToolResult:
    return _record(c, a, TestObject, "O")


def set_ics_condition(c: Ctx, a: dict) -> ToolResult:
    _source(c, a["source_id"])
    _filled(a, "condition")
    item = _support_item(c.store, a["source_id"])
    if item is None:
        raise Refuse(f"Refused: {a['source_id']} has no ICS item; only optional or conditional sources have one.")
    dep = None
    if a["depends_on"] is not None:
        _source(c, a["depends_on"], "depends_on")
        dep = _support_item(c.store, a["depends_on"])
        if dep is None or a["depends_on"] == a["source_id"]:
            raise Refuse(f"Refused: field 'depends_on' must be null or another source that has an ICS item; "
                         f"{a['depends_on']} has none.")
    c.store.add(item.model_copy(update={"status": "c", "group": None, "condition": a["condition"],
                                         "depends_on": dep and dep.id}))
    return _ok(f"{item.id} is now conditional")


def set_ics_group(c: Ctx, a: dict) -> ToolResult:
    ids = a["source_ids"]
    if len(set(ids)) < 2:
        raise Refuse("Refused: field 'source_ids' needs at least two different sources; a group of one is not a group.")
    _filled(a, "group")
    sources = [_source(c, i, "source_ids") for i in ids]
    for s in sources:
        if s.role is None and c.store.roles:
            raise Refuse(f"Refused: {s.id} has no role, and an ICS item is asked of one role; it cannot be in a group.")
    created = 0
    for s in sources:
        item = _support_item(c.store, s.id)
        if item is None:
            feature = s.text if isinstance(s, Requirement) else f"{s.name} is {'supported' if s.kind == 'behaviour' else 'present'}"
            item = ICSItem(id=c.store.next_id("ICS"), source_id=s.id, role=s.role, feature=feature, kind="support",
                           status="o.n", group=a["group"], condition=None, depends_on=None)
            c.store.add(item)
            for check, kind, grp, purpose in ics_drafts(s, item):
                if check == "capability":
                    c.store.add(CoverageItem(id=c.store.next_id("CI"), source_id=s.id, clause_id=s.clause_id,
                                             test_condition_id=None, ics_item_id=item.id, purpose=purpose,
                                             priority=_priority(s), check=check, kind=kind, group=grp,
                                             feasible=True, infeasible_reason=None))
            created += 1
        else:
            c.store.add(item.model_copy(update={"status": "o.n", "group": a["group"], "condition": None,
                                                         "depends_on": None}))
    return _ok(f"{len(sources)} items in group '{a['group']}' ({created} ICS items created)")


def set_ics_value(c: Ctx, a: dict) -> ToolResult:
    s = _source(c, a["source_id"])
    _filled(a, "what")
    if s.role is None and c.store.roles:
        raise Refuse(f"Refused: {s.id} has no role, and an ICS item is asked of one role.")
    item = ICSItem(id=c.store.next_id("ICS"), source_id=s.id, role=s.role, feature=a["what"], kind="value",
                   status="o", group=None, condition=None, depends_on=None)
    c.store.add(item)
    return _ok(f"value item {item.id} added")


def record_test_condition(c: Ctx, a: dict) -> ToolResult:
    s = _source(c, a["source_id"])
    if s.clause_id != c.unit:
        raise Refuse(f"Refused: {s.id} belongs to clause '{s.clause_id}', not to this unit '{c.unit}'.")
    fs = _feature_set_of(c.store, c.unit)
    allowed = {"requirement", "relation", *(fs.techniques if fs else [])}
    if a["technique"] not in allowed:
        raise Refuse(f"Refused: technique '{a['technique']}' is not in this clause's strategy; use one of: "
                     f"{', '.join(sorted(allowed))}.")
    errs = parameter_errors(a["technique"], a["parameters"])
    if errs:
        raise Refuse(f"Refused: field 'parameters' is incomplete for {a['technique']}: {'; '.join(errs)}.")
    same = next((k for k in c.store.conditions.values() if k.source_id == s.id and k.technique == a["technique"]
                 and k.parameters == a["parameters"]), None)
    if same:
        raise Refuse(f"Refused: this is already recorded as {same.id} (same source, technique and parameters). "
                     "Do not record it again.")
    cond = TestCondition(id=c.store.next_id("TCOND"), **a)
    c.store.add(cond)
    ics = _support_item(c.store, s.id)
    drafts = enumerate_items(cond, s)
    for check, kind, group, purpose in drafts:
        c.store.add(CoverageItem(id=c.store.next_id("CI"), source_id=s.id, clause_id=s.clause_id,
                                 test_condition_id=cond.id, ics_item_id=ics.id if ics else None, purpose=purpose,
                                 priority=cond.priority, check=check, kind=kind, group=group, feasible=True,
                                 infeasible_reason=None))
    return _ok(f"{cond.id} recorded; {len(drafts)} coverage items derived")


# ---- designer ----------------------------------------------------------------------------------------------
def mark_infeasible(c: Ctx, a: dict) -> ToolResult:
    item = _batch(c, a["coverage_item_id"])
    _filled(a, "reason")
    if not item.feasible:
        raise Refuse(f"Refused: {item.id} is already marked infeasible.")
    live = next((t for t in c.store.test_cases.values() if t.coverage_item_id == item.id and t.review != "rejected"), None)
    if live:
        raise Refuse(f"Refused: {item.id} already has case {live.id} ({live.review}); it is testable.")
    c.store.add(item.model_copy(update={"feasible": False, "infeasible_reason": a["reason"]}))
    c.store.add(Gap(target=item.id, clause_id=item.clause_id, stage="generate", reason=a["reason"]))
    return _ok(f"{item.id} marked infeasible; gap recorded")


def write_test_case(c: Ctx, a: dict) -> ToolResult:
    item = _batch(c, a["coverage_item_id"])
    if not item.feasible:
        raise Refuse(f"Refused: {item.id} is marked infeasible; no case can be written for it.")
    _filled(a, "objective", "expected_result", "pass_criteria", "steps")
    if any(not s.strip() for s in a["steps"]):
        raise Refuse("Refused: field 'steps' must hold non-empty strings.")
    if a["expected_result"].strip().casefold() in (s.strip().casefold() for s in a["steps"]):
        raise Refuse("Refused: 'expected_result' equals a step; steps are actions, expected_result is what is observed.")
    mine = [t for t in c.store.test_cases.values() if t.coverage_item_id == item.id]
    live = next((t for t in mine if t.review != "rejected"), None)
    if live:
        raise Refuse(f"Refused: {item.id} already has case {live.id} ({live.review}).")
    old = mine[-1] if mine else None
    fields = {k: a[k] for k in ("objective", "preconditions", "inputs", "steps", "expected_result", "pass_criteria")}
    chosen = selection(item.source_id, c.store)
    if item.check == "absence" and chosen:  # X.291 10.4 a): it applies when the item is answered no
        chosen[0] = "!" + chosen[0]
    case = TestCase(id=old.id if old else c.store.next_id("TC"), coverage_item_id=item.id, source_id=item.source_id,
                    kind=item.kind, priority=item.priority, ics_selection=chosen,
                    review="pending", defect=old.defect if old else None,  # the last defect raised against it
                    rejections=old.rejections if old else 0, **fields)
    c.store.add(case)
    return _ok(f"{case.id} written for {item.id}" + (" (replaces the rejected case)" if old else ""))


# ---- reviewer ----------------------------------------------------------------------------------------------
def accept_case(c: Ctx, a: dict) -> ToolResult:
    t = _case(c, a["test_case_id"])
    c.store.add(t.model_copy(update={"review": "accepted"}))
    return _ok(f"{t.id} accepted")


def reject_case(c: Ctx, a: dict) -> ToolResult:
    t = _case(c, a["test_case_id"])
    _filled(a, "defect")
    c.store.add(t.model_copy(update={"review": "rejected", "defect": a["defect"], "rejections": t.rejections + 1}))
    return _ok(f"{t.id} rejected")


# ---- table -------------------------------------------------------------------------------------------------
_ID = _schema(clause_id=STR)
_REQ = dict(name=STR, text=STR, modality=_enum(m.Modality), direction=_enum(m.Direction), conditions=STRS,
            applies_when=STRS, source_quote=STR, role=NSTR)
_OBJ = dict(name=STR, kind=_enum(m.ObjectKind), direction=_enum(m.Direction), presence=_enum(m.Presence),
            condition=NSTR, type=NSTR, value_domain=NSTR, size=NSTR, relations=STRS, applies_when=STRS,
            source_quote=STR, origin=STR, role=NSTR)

# name -> (agents, description, schema, handler)
_TOOLS: dict[str, tuple[tuple[str, ...], str, dict, Callable[[Ctx, dict], ToolResult]]] = {
    "read_clause": (("planner", "analyst", "designer", "reviewer"),
                    "Return the full text of a clause. Call it when you need the exact words of a clause.",
                    _ID, read_clause),
    "search_standard": (("planner", "analyst", "designer", "reviewer"),
                        "Search every clause for a word or phrase (case-insensitive) and return up to 10 matching "
                        "lines as 'clause id: line'. Call it to find where something is defined.",
                        _schema(text=STR), search_standard),
    "declare_role": (("planner",), "Declare a role the standard addresses (for example a client and a server, or "
                     "a sender and a receiver); "
                     "analysts may then attach it to requirements and objects. Call it before the feature sets.",
                     _schema(name=STR, description=STR), declare_role),
    "define_feature_set": (("planner",), "Group clauses into a feature set with its test priority, the techniques "
                           "allowed for its clauses and a completion criterion. Every clause goes in exactly one set.",
                           _schema(objective=STR, priority=_enum(m.Priority),
                                   techniques={"type": "array", "items": _enum(m.Technique)},
                                   completion_criterion=STR, clause_ids=STRS), define_feature_set),
    "exclude_clause": (("planner",), "Leave a clause out of the plan, with the reason (for example that it states "
                       "no testable behaviour). Call it for each clause you do not put in a feature set.",
                       _schema(clause_id=STR, reason=STR), exclude_clause),
    "record_requirement": (("analyst",), "Record one requirement of the unit's clause, quoting its words exactly. "
                           "direction is seen from role: received (it must check or handle something it receives), "
                           "produced (it constrains what the role produces or does) or internal. "
                           "The harness derives its ICS item and coverage items.", _schema(**_REQ),
                           record_requirement),
    "record_object": (("analyst",), "Record one object (field, structure, message, parameter, value or behaviour) "
                      "of the unit's clause, quoting its words exactly. direction is seen from role (received, "
                      "produced or internal). The "
                      "harness derives its ICS item, and coverage items from presence, type, value_domain and size.",
                      _schema(**_OBJ), record_object),
    "set_ics_condition": (("analyst",), "Make the ICS item of an optional or conditional source conditional on a "
                          "condition, naming the source whose support it depends on if the condition is another "
                          "option.", _schema(source_id=STR, condition=STR, depends_on=NSTR), set_ics_condition),
    "set_ics_group": (("analyst",), "Declare that at least one of several alternatives must be supported "
                      "(status o.n); call it with every source of the group. Each alternative gets its own ICS item.",
                      _schema(source_ids=STRS, group=STR), set_ics_group),
    "set_ics_value": (("analyst",), "Declare a value the standard leaves to the implementation (a time-out, a "
                      "size); the supplier states it and it becomes a test input.",
                      _schema(source_id=STR, what=STR), set_ics_value),
    "record_test_condition": (("analyst",), "Record a test condition for a requirement or object of this clause: a "
                              "technique from the feature set's strategy and its parameters; the harness "
                              "enumerates the coverage items. Parameters: equivalence_partitioning {valid, "
                              "invalid}; boundary_value_analysis {min, max}; syntax {alternatives, rules}; "
                              "decision_table {conditions}; state_transition {valid_transitions, invalid_events}; "
                              "scenario {main, alternatives}; requirement {violations}; relation {related, rule}.",
                              _schema(source_id=STR, description=STR, priority=_enum(m.Priority),
                                      technique=_enum(m.Technique), parameters={"type": "object"}),
                              record_test_condition),
    "mark_infeasible": (("designer",), "Mark a coverage item of this unit as impossible to test, with the reason; "
                        "a gap is recorded. Call it instead of writing a case for that item.",
                        _schema(coverage_item_id=STR, reason=STR), mark_infeasible),
    "write_test_case": (("designer",), "Write the one test case for a feasible coverage item of this unit. Steps "
                        "are actions; expected_result is what is observed and must differ from every step.",
                        _schema(coverage_item_id=STR, objective=STR, preconditions=STRS, inputs=STRS, steps=STRS,
                                expected_result=STR, pass_criteria=STR), write_test_case),
    "accept_case": (("reviewer",), "Accept a pending test case that is grounded in the clause, actionable and "
                    "has a correct expected result.", _schema(test_case_id=STR), accept_case),
    "reject_case": (("reviewer",), "Reject a pending test case and state the defect to fix; the designer "
                    "rewrites it.", _schema(test_case_id=STR, defect=STR), reject_case),
    "record_gap": (("planner", "analyst", "designer", "reviewer"),
                   "Record something that cannot be handled, with the reason; target is the id it concerns or null. "
                   "In the analyst's unit, a gap for a sentence that cannot be used quotes that sentence in the "
                   "reason.", _schema(target=NSTR, reason=STR), record_gap),
    "finish_unit": (("planner", "analyst", "designer", "reviewer"),
                    "Call it when the unit's work is done; it refuses and lists what is still open.",
                    _schema(), finish_unit),
}


def _wrap(name: str, schema: dict, fn: Callable[[Ctx, dict], ToolResult], c: Ctx) -> Callable[[dict], ToolResult]:
    def handler(args: dict) -> ToolResult:
        with c.store.lock:  # units may run in parallel: one call at a time reads and writes the store
            try:
                _validate(schema, args)
                result = fn(c, args)
            except Refuse as e:
                result = ToolResult(str(e), is_error=True)
            except Exception as e:  # a bug in a handler must not end the session: the model sees it as a refusal
                result = ToolResult(f"internal error: {type(e).__name__}: {e}", is_error=True)
            c.store.event("tool", name=name, accepted=not result.is_error, agent=c.agent, unit=c.unit)
        return result
    return handler


def tools_for(agent: Agent, store: Store, clauses: dict[str, Clause], unit: str,
              scope: dict[str, Clause] | None = None) -> list[Tool]:
    """`clauses` is the whole document; `scope` the clauses selected for the run (default: all of them)."""
    c = Ctx(agent, store, clauses, unit, clauses if scope is None else scope)
    return [Tool(name, desc, schema, _wrap(name, schema, fn, c))
            for name, (agents, desc, schema, fn) in _TOOLS.items() if agent in agents]
