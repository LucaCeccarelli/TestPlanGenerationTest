"""What each agent reads: a system prompt fixed per agent, and a packet built from the store for one unit."""
import json

from .gates import batch_items, open_items, review_sample
from .models import Clause, Requirement, TestCase
from .store import Store

# One accepted parameter value per technique; the shapes techniques.parameter_errors checks (29119-4:2015 5.2).
PARAMETER_SHAPES: dict[str, dict] = {
    "requirement": {"violations": ["<one way what is received can break it; [] if none can be named>"]},
    "equivalence_partitioning": {"valid": ["<a class of valid values>"], "invalid": ["<a class of invalid values>"]},
    "boundary_value_analysis": {"min": "<lowest valid value, or null>", "max": "<highest valid value, or null>"},
    "syntax": {"alternatives": ["<one allowed form>"], "rules": ["<one rule of the definition>"]},
    "decision_table": {"conditions": ["<one condition>"]},
    "state_transition": {"valid_transitions": ["<state> --<event>--> <state>"],
                         "invalid_events": ["<event that is not allowed in a state>"]},
    "scenario": {"main": "<the main flow>", "alternatives": ["<one alternative flow>"]},
    "relation": {"related": "<the other object or value>", "rule": "<what must hold between the two>"},
}

_TECHNIQUES = """Techniques (ISO/IEC/IEEE 29119-4):
- requirement: a plain obligation; its items check that it is met and, when the role receives what the obligation \
is about, that each listed violation is detected. Fits any clause.
- equivalence_partitioning: an input or field whose values fall into classes that are treated alike (valid classes, \
invalid classes).
- boundary_value_analysis: a value with an ordered range or a size limit (a minimum, a maximum).
- syntax: a structure with a formal definition (an encoding, a grammar, a data definition): its alternatives and its \
rules.
- decision_table: behaviour that depends on a combination of conditions.
- state_transition: a protocol or session that moves between states on events.
- scenario: a flow of steps with a main path and alternative paths.
- relation: a property that must hold between this source and another object or value (equal to it, derived from \
it, unique among them, in the same order, consistent with it). Fits any clause."""

_RULES = """Rules:
1. The standard's text, as shown in the packet or returned by read_clause and search_standard, is your only source. \
Never use outside knowledge of this standard, of related standards or of any existing test suite, even from memory.
2. Every requirement and every object carries a source_quote copied verbatim from its clause: the same words in the \
same order, nothing added, removed or reworded. Only whitespace may differ.
3. When something cannot be done soundly (the text is ambiguous, incomplete or not testable), do not invent: call \
record_gap with a reason that says why.
4. Do not ask questions: nobody will answer. Decide, and act through the tools. Text written outside a tool call is \
not kept.
5. Every field of every tool is required. When the text does not state a value, give null (or [] for a list).
6. A refused call says what to change. Correct the call and try again; never repeat a refused call unchanged.
7. Ids (clauses, requirements, objects, coverage items, test cases) are written exactly as the packet shows them."""

_FINISH = """When the work of the unit is done, call finish_unit. It answers with what is still open, if anything: handle \
each listed item, then call finish_unit again. The unit ends when finish_unit accepts."""

_ROLE = {
    "planner": """You are the planner. You write the test strategy of a conformance test plan for the standard whose \
outline is in the packet (ISO/IEC/IEEE 29119-2, TP5).""",
    "analyst": """You are the analyst. You analyse one clause of a standard into the test basis of a conformance test \
plan: its requirements and objects, the choices it leaves to implementations, and the test conditions that cover them \
(ISO/IEC/IEEE 29119-2, TD2).

A requirement is one sentence that states an obligation, a recommendation or a permission: it contains shall, shall \
not, should, should not or may. Its modality is that verb: shall, shall_not, should, should_not or may.
An object is something the standard defines that a test can check: a data element, a structure, a message, a \
parameter, a fixed value or a behaviour. Give it its exact name as written in the standard (for example the \
identifier of a field, or the name of a message), and record its presence as the text states it: mandatory, optional, conditional, or \
unspecified when the text says nothing.""",
    "designer": """You are the designer. You write the test cases of a conformance test plan for a batch of coverage \
items of one requirement or object (ISO/IEC/IEEE 29119-2, TD3 and TD4).""",
    "reviewer": """You are the reviewer. You judge test cases written by the designer against the text of the \
standard; you did not write them.""",
}

_METHOD = {
    "planner": f"""Working method:
1. Read the outline in the packet: each line is "clause id | title | number of normative sentences". Call \
read_clause when a title does not tell you what a clause contains.
2. Call declare_role once for each role the standard addresses: each kind of implementation or party whose behaviour \
it sets out (for example a client and a server, or a sender and a receiver). Use a short name and a one-line description.
3. Call define_feature_set to group the clauses into feature sets: clauses about the same feature or function go \
together. Give each set an objective, a priority (high, medium or low), the techniques that fit its clauses (always \
include requirement), and a completion criterion (what must be covered before the set is done).
4. Each clause that has at least one normative sentence and is not marked informative must end in exactly one feature \
set, or be excluded with exclude_clause and a reason (for example that it states no behaviour of an implementation). \
Clauses with 0 normative sentences and informative clauses need no decision.
5. Call finish_unit.

{_TECHNIQUES}""",
    "analyst": f"""Working method:
1. Read the clause text and its numbered checklist in the packet. The checklist lists the sentences that contain a \
modal verb.
2. For each requirement, call record_requirement: name (short), text (the requirement restated in one sentence), \
modality, direction (see below), conditions (the conditions the text attaches to it), applies_when (the situations \
it is limited to), source_quote (verbatim), role (see below).
3. For each object, call record_object: name (exact), kind (field, structure, message, parameter, value or \
behaviour), direction, presence, condition (for a conditional object, the condition as stated; else null), type, \
value_domain and size as stated or null, relations (names of related objects), applies_when, source_quote \
(verbatim), origin ("prose" for a sentence, "table" for a table row), role.
   Fill type, value_domain and size whenever the text states them: the harness derives one coverage item from each.
   Role: when the packet lists declared roles, give the role on every requirement and every object: the declared \
role whose behaviour or data it concerns. Give null only when the text does not say whom it applies to. A source \
that leaves a choice to the implementation (an optional or conditional object; may, should, should not) must have a role.
   Direction is seen from that role, which is the implementation under test. A tester can send anything to an \
implementation but can only observe what it produces, so the two sides are tested differently:
   - received: the role receives the object, or the requirement obliges it to check, accept or reject something it \
receives. A tester can send a valid and an invalid one.
   - produced: the role produces or sends the object, or the requirement constrains what it produces, sends or does. \
A tester can only inspect the result.
   - internal: it cannot be observed from outside the role.
   When the text obliges a role to verify, accept or reject what another role produced, record that as its own \
requirement or object, with the verifying role and direction received: tests of invalid data come only from these.
4. The harness derives an ICS item (a question to the supplier) for every optional or conditional object and every \
requirement with may, should or should not. Three cases you must signal yourself:
   a. the condition of an option depends on another option: set_ics_condition(source_id, condition, depends_on), \
depends_on naming the source of that other option (or null);
   b. alternatives of which at least one must be supported: set_ics_group(source_ids, group), with every source of the \
group, after recording each alternative as its own requirement or object;
   c. a value left to the implementation (a time-out, a size): set_ics_value(source_id, what).
5. For each requirement and object, call record_test_condition: source_id, description (what is tested, in one \
sentence), priority (high, medium or low; by default high for shall and shall not, medium for should and should not, \
low for may), technique (one from the packet's list) and parameters (in the shape shown there). If no technique applies, call record_gap with its id as target and the reason.
   For a received requirement that obliges the role to verify, accept or reject something, list in "violations" \
each distinct way the received data can be wrong (one per rule it must satisfy, as the text states them): each gives \
its own test. For a produced requirement give [].
   A source may have several test conditions, one per aspect: for example syntax for the encoding of a field, \
equivalence_partitioning for its values, and relation for each property that ties it to another object.
6. Each sentence of the checklist must end up quoted by a requirement or object, or in a gap: when a sentence cannot \
be used, call record_gap with target null and a reason that contains the whole sentence verbatim.
7. Call finish_unit.

{_TECHNIQUES}""",
    "designer": """Working method:
1. The packet lists the coverage items of the batch. Each has an id, a check, a kind (nominal: valid behaviour; \
negative: an invalid input or a violation, which must be detected; boundary: a value on or just outside a limit) and \
a purpose. Work on the items whose status is "no test case yet" or "rejected"; a rejected item shows the \
reviewer's defect, which the new case must fix.
2. For each such item, call write_test_case once: objective (one sentence); preconditions; inputs (concrete values \
taken from the text; a value the standard leaves to the implementation is named as the supplier's declared value: \
when the packet lists a value ICS item for the source, use that value as a test input, written as "the value \
declared by the supplier in ICS item <id>"); \
steps (concrete actions a test engineer can execute without guessing, one action each, in order); expected_result \
(what the engineer observes; it is not a copy of a step); pass_criteria (how to decide pass or fail).
3. The purpose of an item says which side is tested, and the case must follow it:
   - "as produced by the implementation": the implementation under test produces the object. The steps make it \
produce the object by a valid stimulus, then inspect what it produced. Nothing invalid is sent.
   - "the implementation detects" or "accepts": the implementation under test receives the object. The steps send \
it the stated value; the expected result is the reaction the text requires (a verification step, an error, a \
status, the end of the session). Call search_standard to find it when the clause does not state it.
4. If an item cannot be tested soundly from the text (no observable outcome, or it depends on what the text does not \
define), call mark_infeasible with the reason instead.
5. Call finish_unit.""",
    "reviewer": """Working method:
1. The packet shows each pending test case with its coverage item, the quote it rests on and the clause text.
2. Judge each case on three criteria:
   a. grounded: every step, value and expected result follows from the quoted text or its clause; nothing is invented;
   b. executable: a test engineer can run the steps without guessing a missing value or action;
   c. expected result correct: it is what the text requires for the coverage item's check, and it can be observed.
3. If all three hold, call accept_case. Otherwise call reject_case with the defect: the criterion that fails and what \
to change, in one or two sentences.
4. Call finish_unit.""",
}


def system_prompt(agent: str) -> str:
    return "\n\n".join([_ROLE[agent], _RULES, _METHOD[agent], _FINISH])


# ---- packets -------------------------------------------------------------------------------------------------
def _cut(text: str, n: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 3] + "..."


def _roles(store: Store) -> str:
    return "; ".join(f"{n} ({_cut(d, 60)})" for n, d in store.roles.items()) or "none declared"


def _open(store: Store, clauses: dict[str, Clause], phase: str, unit: str) -> list[str]:
    lines = open_items(store, clauses, phase, unit)
    return ["", "Still open:", *(f"- {x}" for x in lines)] if lines else []


def _planner(store: Store, clauses: dict[str, Clause]) -> str:
    out = [f"Unit: the outline of the standard ({len(clauses)} clauses).", "",
           "Clauses (id | title | normative sentences):"]
    out += [f"{c.id} | {c.title or '-'} | {len(c.sentences)}" + ("" if c.normative else " | informative")
            for c in clauses.values()]
    out += ["", f"Declared roles: {_roles(store)}"]
    if store.feature_sets:
        out += ["", "Feature sets already defined:"]
        out += [f"- {f.id}: {_cut(f.objective, 80)} [{', '.join(f.clause_ids)}]" for f in store.feature_sets.values()]
    if store.excluded:
        out += ["", "Excluded: " + "; ".join(f"{k} ({_cut(r, 60)})" for k, r in store.excluded.items())]
    if store.feature_sets or store.excluded:
        out += _open(store, clauses, "plan", "outline")
    return "\n".join(out)


def _analyst(store: Store, clauses: dict[str, Clause], unit: str) -> str:
    c = clauses[unit]
    fs = next((f for f in store.feature_sets.values() if unit in f.clause_ids), None)
    techniques = ["requirement", *(t for t in (fs.techniques if fs else []) if t != "requirement")]
    out = [f"Unit: clause {unit} \"{c.title}\"" + (f" (feature set {fs.id}: {_cut(fs.objective, 80)})" if fs else ""),
           "", "Clause text:", c.text, "",
           "Checklist (each sentence must be quoted by a requirement or object, or by the reason of a gap):"]
    out += [f"{n}. {s}" for n, s in enumerate(c.sentences, 1)]
    out += ["", f"Declared roles: {_roles(store)}", "",
            "Techniques allowed for this clause, with the shape of their parameters:"]
    out += [f"- {t}: {json.dumps(PARAMETER_SHAPES[t])}" for t in techniques]
    sources = [s for s in [*store.requirements.values(), *store.objects.values()] if s.clause_id == unit]
    gaps = [g for g in store.gaps if g.clause_id == unit]
    if sources or gaps:
        out += ["", "Already recorded for this clause (do not record these again):"]
        for s in sources:
            what = f"requirement ({s.modality})" if isinstance(s, Requirement) else f"object {s.name} ({s.kind}, {s.presence})"
            conds = [f"{k.id} {k.technique}" for k in store.conditions.values() if k.source_id == s.id]
            ics = [f"{i.id} {i.status}" for i in store.ics.values() if i.source_id == s.id]
            extra = (f"; test conditions: {', '.join(conds)}" if conds else "") + (f"; ICS: {', '.join(ics)}" if ics else "")
            out.append(f"- {s.id} {what}: \"{_cut(s.source_quote)}\"{extra}")
        out += [f"- gap{f' on {g.target}' if g.target else ''}: {_cut(g.reason)}" for g in gaps]
        out += _open(store, clauses, "analyse", unit)
    return "\n".join(out)


def _status(store: Store, item_id: str) -> str:
    mine = [t for t in store.test_cases.values() if t.coverage_item_id == item_id]
    live = next((t for t in mine if t.review != "rejected"), None)
    if live:
        return f"case {live.id} ({live.review})"
    if any(g.target == item_id for g in store.gaps):
        return "gap recorded"
    if mine:
        return f"rejected: {mine[-1].defect} -- write it again, fixing the defect"
    return "no test case yet"


def _designer(store: Store, clauses: dict[str, Clause], unit: str) -> str:
    source_id, n = unit.rsplit("#", 1)
    s = store.source(source_id)
    c = clauses[s.clause_id]
    what = f"requirement ({s.modality})" if isinstance(s, Requirement) else \
        f"object {s.name} ({s.kind}, {s.direction}, {s.presence})"
    what += f" ({s.direction})" if isinstance(s, Requirement) else ""
    out = [f"Unit: coverage items of {s.id}, batch {n}.", "",
           f"Source {s.id}: {what}, role {s.role or 'none'}, "
           f"clause {c.id} \"{c.title}\".",
           f"Quote: \"{s.source_quote}\"", "", f"Clause {c.id} text:", c.text, ""]
    ics = [i for i in store.ics.values() if i.source_id == s.id]
    if ics:
        out += [f"ICS items of {s.id} (id | kind | status | feature | condition | group):"]
        out += [f"- {i.id} | {i.kind} | {i.status} | {i.feature} | {i.condition or '-'} | {i.group or '-'}"
                for i in ics] + [""]
    out += ["Coverage items (id | check | kind | purpose | status):"]
    for i in batch_items(store, unit):
        status = _status(store, i.id) if i.feasible else f"infeasible: {i.infeasible_reason}"
        out.append(f"- {i.id} | {i.check} | {i.kind} | {i.purpose} | {status}")
    return "\n".join(out)


def _case(store: Store, t: TestCase) -> list[str]:
    i, s = store.coverage_items[t.coverage_item_id], store.source(t.source_id)
    out = [f"Case {t.id} ({t.review}) for coverage item {i.id} ({i.check}, {i.kind}): {i.purpose}",
           f"Source {s.id}, clause {s.clause_id}, quote: \"{s.source_quote}\""]
    if t.rejections:
        out.append(f"This is a rewrite after a rejection. Earlier defect: {t.defect}")
    out += [f"Objective: {t.objective}", f"Preconditions: {'; '.join(t.preconditions) or 'none'}",
            f"Inputs: {'; '.join(t.inputs) or 'none'}", "Steps:", *(f"  {n}. {x}" for n, x in enumerate(t.steps, 1)),
            f"Expected result: {t.expected_result}", f"Pass criteria: {t.pass_criteria}"]
    return out


def _reviewer(store: Store, clauses: dict[str, Clause], unit: str) -> str:
    fs = store.feature_sets[unit]
    cases = [t for t in review_sample(store, unit) if t.review == "pending"]
    out = [f"Unit: review of feature set {fs.id} ({_cut(fs.objective, 80)}): {len(cases)} pending cases."]
    for cid in dict.fromkeys(store.source(t.source_id).clause_id for t in cases):
        out += ["", f"Clause {cid} \"{clauses[cid].title}\":", clauses[cid].text]
    for t in cases:
        out += ["", *_case(store, t)]
    return "\n".join(out)


def packet(agent: str, store: Store, clauses: dict[str, Clause], unit: str) -> str:
    if agent == "planner":
        return _planner(store, clauses)
    if agent == "analyst":
        return _analyst(store, clauses, unit)
    if agent == "designer":
        return _designer(store, clauses, unit)
    return _reviewer(store, clauses, unit)
