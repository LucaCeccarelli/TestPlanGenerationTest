# Custom Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A harness, `planharness`, that drives a model through the ISO/IEC/IEEE 29119 test design process and the X.291 ICS rules to write a conformance test plan from a standard's PDF.

**Architecture:** Phases and gates in code (plan, analyse, design, review, assemble). Inside a unit a model works in a fresh session with validating tools. All state is an append-only journal replayed on start. The model is reached through a `Provider` that runs one session; three providers exist (`ollama`, `claude-code`, `scripted`).

**Tech Stack:** Python 3.12, `uv`, `pydantic`, `pymupdf`, `ollama`, `claude-agent-sdk`, `pytest`.

**Spec:** `method3-harness/custom/docs/superpowers/specs/2026-11-30-custom-harness-design.md`. Read it first; this plan does not repeat its reasoning.

## Global Constraints

- Everything lives in `method3-harness/custom/`. Nothing is imported from, or shared with, `method1-rag/` or `method2-deterministic/`.
- No rule, prompt or threshold is derived from ISO/IEC TS 18013-6 or from a score. Each rule cites its clause of 29119 or X.291 in a comment.
- Never commit the standard or text derived from it: `input/`, `output/`, `work/`, `trace/`, `runs/` are ignored by `method3-harness/.gitignore`. Test fixtures are invented text, never the standard.
- Do not commit unless the user asks. A task is done when its tests pass; where a step says "commit", skip it if no commit was requested.
- Every field of every tool schema is listed in `required`; a field the clause does not state is given as `null`.
- Output `output/plan.json` follows the format in the prompt of `method3-harness/claude-code/README.md` exactly (field names and vocabularies).
- Constants, from the spec: 30 turns per session, 3 sessions per unit, 10 coverage items per designer unit, 3 reviewed cases per feature set, context trimming at 60 % of the window, `num_ctx` 32768.
- Run tests with `uv run python -m pytest -q` from `method3-harness/custom/` (not `uv run pytest`: a shell hook rewrites it).

## Review Focus

1. The model calls an unknown tool, or a known tool with a missing or mistyped field: the call is refused with a message naming the field, and the session continues.
2. The journal's last line is cut (crash while writing): replay ignores that line and the run resumes.
3. A unit whose model never calls `finish_unit`, or repeats a refused call: the session ends on the turn budget, a continuation happens only if something was recorded, and what is left becomes gaps.
4. The provider fails mid-run (Ollama down, rate limit, expired login): the run stops with the error, nothing is turned into a gap, and rerunning the command resumes.
5. A document with no numbered heading, or a clause with no normative sentence: ingest returns usable clauses and the phases complete without a session for that clause.

Each has a test in the task that owns the code (Tasks 7, 2, 9, 9, 3).

## File Structure

```
method3-harness/custom/
  pyproject.toml
  planharness/
    __init__.py
    models.py        record types and vocabularies (29119-3, plan.json)
    store.py         the journal: append, replay, queries, ids
    ingest.py        PDF -> clauses, normative sentences
    techniques.py    29119-4 rules: test condition -> coverage items
    ics.py           X.291 / 9646-7: ICS items and what they drive
    gates.py         what is still open in a unit and in a phase
    tools.py         the tools of each agent, with their validation
    prompts.py       system prompt and packet of each agent
    runner.py        phases, units, sessions, budget, review loop
    assemble.py      plan.json, model.json, ics.json, report.md, run.md
    cli.py           planharness run ...
    providers/
      __init__.py    Tool, ToolResult, SessionResult, Event, Provider, get_provider
      scripted.py
      ollama.py
      claude_code.py
  tests/
    conftest.py      fixture PDF built from invented text
    test_*.py        one per module
```

---

### Task 1: Project and record types

**Files:**
- Create: `pyproject.toml`, `planharness/__init__.py`, `planharness/models.py`
- Test: `tests/test_models.py`

**Interfaces:**
- Produces, in `planharness.models` (pydantic `BaseModel`s, `extra="forbid"`):
  - Literals: `Modality` = shall, shall_not, should, should_not, may. `Presence` = mandatory, optional, conditional, unspecified. `ObjectKind` = field, structure, message, parameter, value, behaviour. `Direction` = received, produced, internal. `Kind` = nominal, negative, boundary. `Group` = capability, valid_behaviour, invalid_behaviour, inopportune_behaviour. `Check` = the 18 values of the plan format. `Technique` = equivalence_partitioning, boundary_value_analysis, syntax, decision_table, state_transition, scenario, requirement. `Priority` = high, medium, low. `Stage` = extract, model, generate.
  - `Clause(id, title, text, normative: bool, sentences: list[str])`
  - `FeatureSet(id, objective, priority, techniques: list[Technique], completion_criterion: str, clause_ids: list[str])`
  - `Requirement(id, clause_id, name, text, modality, conditions: list[str], applies_when: list[str], source_quote, role: str | None)`
  - `TestObject(id, clause_id, name, kind, direction, presence, condition, type, value_domain, size, relations: list[str], applies_when: list[str], source_quote, origin: str, role: str | None)` (the five middle fields are `str | None`)
  - `ICSItem(id, source_id, role: str | None, feature, kind: Literal["support", "value"], status: Literal["o", "o.n", "c"], group: str | None, condition: str | None, depends_on: str | None)`
  - `TestCondition(id, source_id, description, priority, technique, parameters: dict)`
  - `CoverageItem(id, source_id, clause_id, test_condition_id: str | None, ics_item_id: str | None, purpose, priority, check, kind, group, feasible: bool, infeasible_reason: str | None)`
  - `TestCase(id, coverage_item_id, source_id, kind, priority, objective, preconditions: list[str], inputs: list[str], steps: list[str], expected_result, pass_criteria, ics_selection: list[str], review: Literal["pending", "accepted", "rejected"], defect: str | None, rejections: int)`
  - `Gap(target: str | None, clause_id, stage, reason)`

- [ ] **Step 1: Write the failing tests** in `tests/test_models.py`:

```python
def test_vocabularies_match_the_plan_format():
    assert set(get_args(Check)) == {"presence", "absence", "encoding_valid", "encoding_invalid", "value_valid",
        "value_invalid", "boundary_min", "boundary_max", "boundary_outside", "consistency", "condition_true",
        "condition_false", "nominal", "negative", "boundary", "capability", "inopportune", "reference"}

def test_unknown_field_is_rejected():
    with pytest.raises(ValidationError):
        Gap(target=None, clause_id="1", stage="extract", reason="r", extra=1)
```

- [ ] **Step 2: Run** `uv run python -m pytest -q tests/test_models.py`. Expected: FAIL, module not found.
- [ ] **Step 3: Create `pyproject.toml`** (project `planharness`, `requires-python = ">=3.12"`, dependencies `ollama`, `claude-agent-sdk`, `pydantic`, `pymupdf`; dependency group `dev = ["pytest"]`; script `planharness = "planharness.cli:main"`; hatchling, package `planharness`) **and `planharness/models.py`** with the types above.
- [ ] **Step 4: Run** `uv sync && uv run python -m pytest -q tests/test_models.py`. Expected: PASS.

---

### Task 2: The journal store

**Files:**
- Create: `planharness/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: the record types of Task 1.
- Produces:
  - `Store.open(path: str) -> Store` creates the file if absent and replays it.
  - `Store.add(record: BaseModel) -> None` appends `{"type": <class name>, "data": {...}}` and applies it. A record whose id already exists **replaces** the earlier one (this is how a test case is reviewed or a coverage item marked infeasible).
  - `Store.event(kind: str, **data) -> None` appends `{"type": "event", "kind": kind, ...}`. Kinds used later: `phase_done` (phase), `unit_done` (phase, unit), `session` (phase, unit, stop, turns, input_tokens, output_tokens, model_seconds), `tool` (name, accepted: bool), `restart`.
  - `Store.next_id(prefix: str) -> str` gives `R-0001`, `O-0001`, `FS-0001`, `ICS-0001`, `TCOND-0001`, `CI-0001`, `TC-0001`, counting what the store holds.
  - Attributes, each a dict by id in insertion order: `feature_sets`, `requirements`, `objects`, `ics`, `conditions`, `coverage_items`, `test_cases`; lists `gaps`, `events`; dict `roles: dict[str, str]` (name to description) and dict `excluded: dict[str, str]` (clause id to reason), filled by events `role` and `exclude`.
  - `Store.source(id: str) -> Requirement | TestObject` (KeyError if unknown).
  - `Store.done(phase: str, unit: str | None = None) -> bool`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_replay_restores_state(tmp_path):
    p = str(tmp_path / "j.jsonl"); s = Store.open(p)
    s.add(Gap(target=None, clause_id="1", stage="extract", reason="r")); s.event("unit_done", phase="analyse", unit="1")
    t = Store.open(p)
    assert len(t.gaps) == 1 and t.done("analyse", "1") and not t.done("analyse", "2")

def test_same_id_replaces(tmp_path): ...   # add a TestCase, add it again with review="accepted": one case, accepted, after replay too

def test_truncated_last_line_is_ignored(tmp_path):
    p = tmp_path / "j.jsonl"; s = Store.open(str(p)); s.event("phase_done", phase="plan")
    p.write_text(p.read_text() + '{"type": "Gap", "data": {"targ')
    assert Store.open(str(p)).done("plan")

def test_next_id_counts_existing(tmp_path): ...   # two requirements added -> next_id("R") == "R-0003"
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement `Store`.** Each append is one `open(..., "a")`, write, close. Replay skips a line that is not valid JSON only if it is the last one; an invalid line elsewhere raises.
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 3: Ingest

**Files:**
- Create: `planharness/ingest.py`, `tests/conftest.py`
- Test: `tests/test_ingest.py`

**Interfaces:**
- Produces:
  - `ingest(pdf_path: str) -> list[Clause]`
  - `normative_sentences(text: str) -> list[str]`: the sentences containing `shall not`, `shall`, `should not`, `should` or `may` as whole words, whitespace collapsed.
  - `find_quote(text: str, quote: str) -> bool`: true when the quote occurs in the text, both with whitespace collapsed.
  - In `tests/conftest.py`: fixture `sample_pdf` (a path) built with `pymupdf` from this invented text, one clause per heading: `1 Scope`, `2 Messages`, `2.1 Request` ("The reader shall send a request. The request may carry a nonce of 8 to 64 bytes."), `2.2 Response` ("The device shall answer within 5 seconds. Field status is mandatory. Field detail is optional."), `Annex A (informative)` with `A.1 Examples` ("An implementation should log errors.").

- [ ] **Step 1: Write the failing tests**:

```python
def test_clauses_in_order(sample_pdf):
    assert [c.id for c in ingest(sample_pdf)] == ["1", "2", "2.1", "2.2", "A", "A.1"]

def test_checklist_and_informative_flag(sample_pdf):
    c = {c.id: c for c in ingest(sample_pdf)}
    assert len(c["2.1"].sentences) == 2 and c["1"].sentences == []
    assert c["2.1"].normative and not c["A.1"].normative

def test_no_heading_gives_one_clause(tmp_path): ...   # a PDF of plain text -> one Clause with id "0"

def test_find_quote_ignores_whitespace():
    assert find_quote("The reader  shall\nsend a request.", "reader shall send") and not find_quote("abc", "abd")
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Text with `page.get_text()`. A heading is a line `<number> <title>` or `Annex <letter> ...`, where number is `\d{1,2}(\.\d{1,2}){0,6}` or a letter followed by `.\d` groups, accepted only if it follows the previous heading in reading order (a child `.1`, a next sibling, or the next top-level clause; first annex after the last numbered clause). This is what rejects object identifiers and table rows. A clause under an annex whose heading line contains `(informative)` has `normative=False`. Tables: append `page.find_tables()` rows as `cell | cell` lines to the clause they fall in.
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 4: Technique rules

**Files:**
- Create: `planharness/techniques.py`
- Test: `tests/test_techniques.py`

**Interfaces:**
- Produces:
  - `parameter_errors(technique: Technique, parameters: dict) -> list[str]` (empty when valid). Shapes: equivalence_partitioning `{"valid": [str], "invalid": [str]}` (at least one partition); boundary_value_analysis `{"min": str | None, "max": str | None}` (at least one); syntax `{"alternatives": [str], "rules": [str]}`; decision_table `{"conditions": [str]}` (at least one); state_transition `{"valid_transitions": [str], "invalid_events": [str]}`; scenario `{"main": str, "alternatives": [str]}`; requirement `{}`.
  - `Draft = tuple[Check, Kind, Group, str]` (the string is the purpose).
  - `enumerate_items(condition: TestCondition, source: Requirement | TestObject) -> list[Draft]`
  - `coverage(items: list[CoverageItem], cases: list[TestCase]) -> tuple[int, int, int]`: covered, identified, infeasible (29119-4 cl. 6.1).

- [ ] **Step 1: Write the failing tests**, one per row of the spec's technique table. The counts are the rule:

```python
def checks(technique, parameters):
    return [d[0] for d in enumerate_items(cond(technique, parameters), OBJ)]

def test_equivalence_partitioning():      # 29119-4 5.2.1: one item per partition
    assert checks("equivalence_partitioning", {"valid": ["a", "b"], "invalid": ["c"]}) == ["value_valid", "value_valid", "value_invalid"]

def test_boundary_two_value():            # 5.2.3: on each boundary and just outside
    assert checks("boundary_value_analysis", {"min": "8", "max": "64"}) == ["boundary_min", "boundary_outside", "boundary_max", "boundary_outside"]
    assert checks("boundary_value_analysis", {"min": None, "max": "64"}) == ["boundary_max", "boundary_outside"]

def test_syntax():                        # 5.2.4: an option per alternative, a mutation per rule
    assert checks("syntax", {"alternatives": ["x", "y"], "rules": ["r"]}) == ["encoding_valid", "encoding_valid", "encoding_invalid"]

def test_decision_table():                # 5.2.6: all true, then each one false
    assert checks("decision_table", {"conditions": ["p", "q"]}) == ["condition_true", "condition_false", "condition_false"]

def test_state_transition():              # 5.2.8, 0-switch
    assert checks("state_transition", {"valid_transitions": ["idle->busy"], "invalid_events": ["data in idle"]}) == ["nominal", "inopportune"]

def test_scenario():                      # 5.2.9
    assert checks("scenario", {"main": "m", "alternatives": ["a"]}) == ["nominal", "negative"]

def test_requirement():                   # X.291 10.3.5
    assert checks("requirement", {}) == ["nominal", "negative"]

def test_groups_and_kinds():              # X.291 10.2.1: invalid side -> invalid_behaviour, invalid event -> inopportune
    d = enumerate_items(cond("boundary_value_analysis", {"min": "8", "max": None}), OBJ)
    assert [(k, g) for _, k, g, _ in d] == [("boundary", "valid_behaviour"), ("boundary", "invalid_behaviour")]

def test_parameter_errors():
    assert parameter_errors("boundary_value_analysis", {"min": None, "max": None})
    assert parameter_errors("decision_table", {}) and not parameter_errors("requirement", {})

def test_coverage_counts_infeasible_apart(): ...   # 3 items, 1 with a case, 1 infeasible -> (1, 3, 1)
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Kind: `boundary` for boundary checks, `negative` for invalid-side checks and `condition_false`, else `nominal`. Group: `inopportune_behaviour` for `inopportune`; `invalid_behaviour` for `value_invalid`, `encoding_invalid`, `boundary_outside`, `negative`, `condition_false`; else `valid_behaviour`. Each purpose is one sentence naming the source (`source.name or source.text`) and the partition, bound, alternative, condition, transition or scenario it exercises. X.291 10.3.2 holds because each draft carries one variation.
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 5: ICS

**Files:**
- Create: `planharness/ics.py`
- Test: `tests/test_ics.py`

**Interfaces:**
- Consumes: Task 1 types, `Draft` of Task 4.
- Produces:
  - `derive_item(source: Requirement | TestObject, clause: Clause, new_id: str) -> ICSItem | None`
  - `ics_drafts(source: Requirement | TestObject, item: ICSItem | None) -> list[Draft]`
  - `selection(source_id: str, store: Store) -> list[str]`: the ids of the ICS item of the source and of the items it depends on.

- [ ] **Step 1: Write the failing tests** (the table of the spec's "ICS method"):

```python
def test_optional_object_gets_an_item():
    i = derive_item(obj(presence="optional"), NORMATIVE, "ICS-0001")
    assert (i.kind, i.status) == ("support", "o")

def test_conditional_object_keeps_its_condition():
    i = derive_item(obj(presence="conditional", condition="if NFC is used"), NORMATIVE, "ICS-0001")
    assert (i.status, i.condition) == ("c", "if NFC is used")

@pytest.mark.parametrize("modality", ["may", "should", "should_not"])
def test_option_granting_requirement_gets_an_item(modality): ...   # status "o"

@pytest.mark.parametrize("source", [obj(presence="mandatory"), obj(presence="unspecified"), req(modality="shall"), req(modality="shall_not")])
def test_no_choice_no_item(source):
    assert derive_item(source, NORMATIVE, "ICS-0001") is None

def test_informative_clause_gives_no_item():
    assert derive_item(obj(presence="optional"), INFORMATIVE, "ICS-0001") is None

def test_what_the_ics_drives():           # X.291 10.4 a
    assert [d[0] for d in ics_drafts(obj(presence="mandatory"), None)] == ["presence"]
    assert [d[0] for d in ics_drafts(obj(presence="optional"), ITEM)] == ["capability", "absence"]
    assert [d[0] for d in ics_drafts(req(modality="may"), ITEM)] == ["capability"]
    assert ics_drafts(req(modality="shall"), None) == []

def test_selection_follows_depends_on(tmp_path): ...   # item B depends_on A -> selection(source of B) == [B.id, A.id]
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `feature` is `"<name> is present"` for a field, structure, message, parameter or value, `"<name> is supported"` for a behaviour, and the requirement's text for a requirement. The role is copied from the source. `capability` has kind `nominal`, group `capability`; `presence` is nominal, `valid_behaviour`; `absence` is negative, `invalid_behaviour`.
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 6: Provider interface and the scripted provider

**Files:**
- Create: `planharness/providers/__init__.py`, `planharness/providers/scripted.py`
- Test: `tests/test_scripted.py`

**Interfaces:**
- Produces, in `planharness.providers`: the dataclasses `Tool`, `ToolResult`, `SessionResult` and the protocol `Provider` exactly as in the spec's "Provider adapter"; `Event(kind: Literal["reply", "tool_call", "tool_result"], name: str | None, data: dict | str)`; `class ProviderError(Exception)` for a failure of the provider itself; `get_provider(name: str, model: str) -> Provider` for `ollama` and `claude-code` (ValueError otherwise; the two real classes are imported lazily).
- Produces, in `planharness.providers.scripted`: `ScriptedProvider(script: Callable[[str, str, list[Tool]], Iterable[tuple[str, dict]]])`. For each session it calls `script(system, packet, tools)` and plays the `(tool name, arguments)` pairs in order, one turn each.

- [ ] **Step 1: Write the failing tests**:

```python
def test_plays_calls_and_stops_on_finish():
    seen = []
    tools = [Tool("a", "", {}, lambda args: seen.append(args) or ToolResult("ok")),
             Tool("finish_unit", "", {}, lambda args: ToolResult("done", ends_session=True))]
    r = ScriptedProvider(lambda s, p, t: [("a", {"x": 1}), ("finish_unit", {}), ("a", {"x": 2})]).run_session("s", "p", tools, 30, lambda e: None)
    assert (r.stop, r.turns, seen) == ("finished", 2, [{"x": 1}])

def test_budget(): ...          # 5 scripted calls, max_turns=3 -> stop == "budget", turns == 3
def test_script_exhausted(): ...   # no finish -> stop == "budget"
def test_unknown_tool_reaches_no_handler(): ...   # ("nope", {}) -> an Event tool_result with an error text, the session goes on
def test_events_are_reported(): ...   # one tool_call and one tool_result event per call
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 7: Tools

**Files:**
- Create: `planharness/tools.py`
- Test: `tests/test_tools.py`

**Interfaces:**
- Consumes: `Store`, `Clause`, `find_quote`, `parameter_errors`, `enumerate_items`, `derive_item`, `ics_drafts`, `selection`, `Tool`, `ToolResult`, `open_items` (Task 8; write Task 8 first if working alone).
- Produces: `tools_for(agent: Literal["planner", "analyst", "designer", "reviewer"], store: Store, clauses: dict[str, Clause], unit: str) -> list[Tool]`. Tool names, arguments (all required) and effects:

| Tool | Arguments | On success |
|---|---|---|
| `read_clause` (all) | `clause_id` | returns the clause text |
| `search_standard` (all) | `text` | returns up to 10 `clause id: line` hits |
| `declare_role` (planner) | `name`, `description` | event `role` |
| `define_feature_set` (planner) | `objective`, `priority`, `techniques`, `completion_criterion`, `clause_ids` | adds a `FeatureSet` |
| `exclude_clause` (planner) | `clause_id`, `reason` | event `exclude` |
| `record_requirement` (analyst) | the `Requirement` fields but `id`, `clause_id` | adds it with the unit's clause id, derives its ICS item, adds the `ics_drafts` coverage items |
| `record_object` (analyst) | the `TestObject` fields but `id`, `clause_id` | the same for an object |
| `set_ics_condition` (analyst) | `source_id`, `condition`, `depends_on` | updates the ICS item |
| `set_ics_group` (analyst) | `source_ids`, `group` | sets status `o.n` and the group on each item |
| `set_ics_value` (analyst) | `source_id`, `what` | adds a `value` ICS item |
| `record_test_condition` (analyst) | `source_id`, `description`, `priority`, `technique`, `parameters` | adds the condition and its enumerated coverage items |
| `mark_infeasible` (designer) | `coverage_item_id`, `reason` | sets `feasible=False`, adds a `Gap` (stage generate) |
| `write_test_case` (designer) | `coverage_item_id`, `objective`, `preconditions`, `inputs`, `steps`, `expected_result`, `pass_criteria` | adds a `TestCase` with kind, priority, source and `ics_selection` from the item |
| `accept_case`, `reject_case` (reviewer) | `test_case_id` (+ `defect`) | sets `review`; a reject increments `rejections` |
| `record_gap` (all) | `target`, `reason` | adds a `Gap` with the unit's clause and the agent's stage |
| `finish_unit` (all) | none | `ends_session=True` |

Every handler first validates its arguments against its schema, appends a `tool` event with `accepted`, and never raises: a refusal is `ToolResult(text, is_error=True)`. A role in `record_requirement` / `record_object` must be null or a declared role.

- [ ] **Step 1: Write the failing tests**, one per refusal in the spec's tool table and one success per tool. The refusals:

```python
def test_quote_must_be_verbatim(): ...            # record_requirement with a quote absent from the clause -> is_error, nothing stored
def test_whitespace_in_quote_is_tolerated(): ...
def test_unknown_role_is_refused(): ...
def test_technique_outside_the_strategy(): ...     # feature set allows only "requirement"; record_test_condition with "scenario" -> is_error naming the allowed ones
def test_incomplete_parameters(): ...              # boundary_value_analysis with min and max null -> is_error
def test_clause_assigned_twice(): ...              # define_feature_set on an already assigned clause -> is_error
def test_group_of_one(): ...                       # set_ics_group with one source -> is_error
def test_test_case_checks(): ...                   # empty steps; expected_result equal to a step; item that already has an accepted or pending case -> is_error
def test_rewrite_after_rejection_is_allowed(): ...
def test_empty_reason_or_defect(): ...
def test_finish_unit_lists_open_items(): ...       # analyst unit with an uncleared sentence -> is_error, text contains the sentence
def test_missing_field_names_the_field():          # Review Focus 1
    r = call(tools, "record_gap", {"target": None})
    assert r.is_error and "reason" in r.text
```

and the chain a success builds:

```python
def test_recording_an_optional_object_builds_the_chain(store, tools):
    call(tools, "record_object", OBJECT_ARGS | {"presence": "optional"})
    assert len(store.objects) == 1 and len(store.ics) == 1
    assert [c.check for c in store.coverage_items.values()] == ["capability", "absence"]
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Schemas are written by hand as JSON Schema dicts with every property in `required` and `"additionalProperties": false`; nullable fields use `"type": ["string", "null"]`. Argument validation is the pydantic model of the record where one exists, else a small check; a refusal names the field and the accepted values. Tool results are short: the new id and the counts of what was derived.
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 8: Gates

**Files:**
- Create: `planharness/gates.py`
- Test: `tests/test_gates.py`

**Interfaces:**
- Produces:
  - `open_items(store: Store, clauses: dict[str, Clause], phase: Literal["plan", "analyse", "design", "review"], unit: str) -> list[str]`: one human-readable line per thing that stops the unit from finishing.
  - `traceability_errors(store: Store) -> list[str]`: records pointing at an id that does not exist, in either direction.

Rules (the "Gate" column of the spec's phase table):
- plan (unit `"outline"`): every clause with at least one sentence is in exactly one feature set or in `store.excluded`.
- analyse (unit = clause id): every sentence of the clause is contained in the `source_quote` of a requirement or object of that clause, or the clause has a gap whose reason quotes it (`find_quote` either way); every requirement and object of the clause has a test condition, or coverage items from the ICS, or a gap targeting it.
- design (unit = `"<source id>#<n>"`, the n-th batch of ten): every coverage item of the batch has a test case not rejected, or is infeasible, or has a gap targeting it.
- review (unit = feature set id): every sampled case is accepted or rejected.

- [ ] **Step 1: Write the failing tests**: for each phase, one store that passes (`== []`) and one per rule that fails, asserting the offending sentence, source id or coverage item id appears in the returned line. Plus `test_traceability_errors_names_the_dangling_id`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 9: Prompts and the runner

**Files:**
- Create: `planharness/prompts.py`, `planharness/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `system_prompt(agent: str) -> str` and `packet(agent: str, store: Store, clauses: dict[str, Clause], unit: str) -> str`. The system prompt states the role, the rules of `method3-harness/README.md` (the PDF is the only source, verbatim quotes, a gap instead of an unsound item) and how to finish. It is byte-identical for every session of an agent. The packet: planner, the outline (`id  title  n normative sentences`, informative marked); analyst, the clause text, its numbered checklist, the declared roles, the feature set's techniques with their parameter shapes, and what is already recorded for the clause; designer, the source, its clause text and the batch's coverage items with what each already has; reviewer, each sampled case with its source quote and clause text, and a rejected case's defect when it is a rewrite.
  - `run(pdf: str, out_dir: str, provider: Provider, clause_ids: list[str] | None = None, reviewer: Provider | None = None, log: Callable[[str], None] = print) -> Store`
  - Constants `MAX_TURNS = 30`, `MAX_SESSIONS = 3`, `BATCH = 10`, `REVIEW_SAMPLE = 3`.

Behaviour of `run`:
1. `Store.open(out_dir + "/work/journal.jsonl")`; if it already held anything, `event("restart")`. `ingest`; with `clause_ids`, keep those clauses.
2. For each phase in order plan, analyse, design, review, skipping what `store.done` reports: build the units (plan: `["outline"]`; analyse: each normative clause with sentences that is in a feature set; design: each source's coverage items without a case, in batches of ten, as `"<source id>#<n>"`; review: each feature set, sampling the first `REVIEW_SAMPLE` pending cases).
3. For a unit: up to `MAX_SESSIONS` times, run `provider.run_session(system_prompt, packet, tools_for(...), MAX_TURNS, on_event)`, record a `session` event, and stop when `open_items` is empty. Continue to a further session only if the store grew during the last one. After the last session, each line of `open_items` becomes a `Gap`. Then `event("unit_done")`.
4. Review: a rejected case sends its coverage item back to one designer session (packet shows the defect); a case rejected twice becomes a gap and is removed from the plan.
5. A `ProviderError` is not caught: the run stops, the journal is intact.

- [ ] **Step 1: Write the failing tests**, with a `ScriptedProvider` whose script reads the packet and the store (the fixture PDF of Task 3):

```python
def test_end_to_end_on_the_fixture(tmp_path, sample_pdf):
    store = run(sample_pdf, str(tmp_path), ScriptedProvider(good_script))
    assert store.done("review") and store.gaps == []
    assert all(any(t.coverage_item_id == c.id for t in store.test_cases.values()) for c in store.coverage_items.values())

def test_resume_does_not_redo(tmp_path, sample_pdf): ...   # stop the script after two analyst units (raise ProviderError), run again: no duplicate requirement, a "restart" event, same final counts as an uninterrupted run
def test_provider_error_stops_the_run_and_makes_no_gap(tmp_path, sample_pdf): ...   # Review Focus 4
def test_unit_out_of_budget_becomes_gaps(tmp_path, sample_pdf): ...   # an analyst that never records anything: one session only (no progress), each checklist sentence a Gap, Review Focus 3
def test_continuation_only_on_progress(tmp_path, sample_pdf): ...   # records one item per session and never finishes: exactly MAX_SESSIONS sessions
def test_rejected_case_is_rewritten_once_then_gapped(tmp_path, sample_pdf): ...
def test_clause_without_normative_sentence_runs_no_session(tmp_path, sample_pdf): ...   # Review Focus 5: no analyse session for clause "1"
def test_clause_filter(tmp_path, sample_pdf): ...   # clause_ids=["2.1"]: only that clause is analysed
def test_system_prompt_is_stable():
    assert system_prompt("analyst") == system_prompt("analyst") and "verbatim" in system_prompt("analyst")
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement `prompts.py` then `runner.py`.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 10: Assemble the outputs

**Files:**
- Create: `planharness/assemble.py`
- Test: `tests/test_assemble.py`

**Interfaces:**
- Consumes: `Store`, `coverage`, `traceability_errors`.
- Produces: `write_outputs(store: Store, clauses: dict[str, Clause], out_dir: str, pdf: str, model: str, provider: str) -> None`, writing:
  - `output/plan.json`: `source` (`path`, `generated_at` in ISO 8601 UTC, `model`), `requirements`, `objects` (without `role`), `coverage_items` (`id`, `source_id`, `clause_id`, `check`, `kind`, `group`, `purpose`; feasible ones only), `test_cases` (plan-format fields only; rejected-twice cases absent), `traceability` (one entry per source), `gaps` (`source_id` = target, `clause_id`, `stage`, `reason`, `attempts` = 1).
  - `output/model.json`: feature sets, roles, test conditions, the full coverage items and test cases (with `priority`, `ics_selection`, review state).
  - `output/ics.json`: the ICS items grouped by role.
  - `output/report.md`: counts; one table row per feature set and technique with covered, identified, infeasible and both coverage rates, beside the completion criterion; the gaps by stage; the tailoring statement of the spec.
  - `trace/run.md`: provider, model, start and end, restarts, sessions, turns, tokens in and out, model time, per tool the calls accepted and refused, units that ended on the budget.

- [ ] **Step 1: Write the failing tests** on the store produced by the end-to-end run of Task 9:

```python
def test_plan_follows_the_common_format(out):
    p = json.load(open(out / "output/plan.json"))
    assert set(p) == {"source", "requirements", "objects", "coverage_items", "test_cases", "traceability", "gaps"}
    assert set(p["test_cases"][0]) == {"id", "source_id", "coverage_item_id", "kind", "objective", "preconditions", "inputs", "steps", "expected_result", "pass_criteria"}
    ids = {x["id"] for x in p["requirements"] + p["objects"]}
    assert all(c["source_id"] in ids for c in p["coverage_items"])

def test_one_case_per_coverage_item(out): ...
def test_ics_is_grouped_by_role(out): ...
def test_report_gives_coverage_per_technique(out): ...   # the fixture's numbers
def test_run_record_counts_refused_calls(out): ...
def test_traceability_error_fails_loudly(tmp_path): ...   # a store with a dangling id -> write_outputs raises ValueError naming it
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 11: Command line

**Files:**
- Create: `planharness/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int`. `planharness run PDF --out DIR [--provider ollama|claude-code] [--model M] [--reviewer-model M] [--clauses 7.1,7.2]`. Defaults: provider `ollama`, model `qwen3.8:27b`. It calls `run` then `write_outputs`. Exit 0 on a written plan, 1 on a `ProviderError` or a missing PDF (message on stderr, journal kept), 2 on bad arguments.

- [ ] **Step 1: Write the failing tests**: `test_missing_pdf_exits_1`, `test_unknown_provider_exits_2`, `test_provider_error_exits_1_and_keeps_the_journal` (monkeypatch `get_provider` to return a provider that raises), `test_run_writes_the_plan` (monkeypatch `get_provider` to return the scripted provider of Task 9).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement with `argparse`.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 12: Ollama provider

**Files:**
- Create: `planharness/providers/ollama.py`
- Test: `tests/test_ollama_provider.py`

**Interfaces:**
- Produces: `OllamaProvider(model: str, host: str | None = None, num_ctx: int = 32768, timeout: float = 3600)` implementing `Provider`. Environment: `OLLAMA_HOST`, `PLANHARNESS_NUM_CTX`.

Behaviour: messages start as system + packet. Each turn is one non-streamed `client.chat(model, messages, tools=[...], think=True, options={"num_ctx": ..., "temperature": 0})`. A reply with tool calls: each is run through its handler (unknown name: an error result), and results are appended as `tool` messages. A reply with no tool call gets one user message `Call a tool, or finish_unit when the unit is complete.` and counts as a turn. The session ends on `ends_session`, on the budget, or raises `ProviderError` on any client exception. Tokens are summed from `prompt_eval_count` and `eval_count`, model time from `total_duration`. When `prompt_eval_count` passes 60 % of `num_ctx`, every tool result older than the last four is replaced by `[result removed to save space]`.

- [ ] **Step 1: Write the failing tests** with a fake client injected through a `client=` keyword:

```python
def test_tool_calls_are_executed_and_returned(): ...     # the second chat call receives a "tool" message with the handler's text
def test_text_reply_gets_a_nudge_and_counts_a_turn(): ...
def test_finish_ends_the_session(): ...
def test_budget(): ...
def test_tokens_and_time_are_summed(): ...
def test_unknown_tool_is_an_error_result_not_an_exception(): ...
def test_client_exception_becomes_provider_error(): ...
def test_old_results_are_stubbed_past_60_percent(): ...
def test_every_request_sets_num_ctx_and_thinking(): ...
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 13: Claude Code provider

**Files:**
- Create: `planharness/providers/claude_code.py`
- Test: `tests/test_claude_code_provider.py`

**Interfaces:**
- Produces: `ClaudeCodeProvider(model: str)` implementing `Provider` with the Claude Agent SDK.

Behaviour: each `Tool` becomes an SDK tool (`@tool(name, description, schema)`) whose async function calls the handler, reports the events, and returns `{"content": [{"type": "text", "text": ...}], "is_error": ...}`. Options: `system_prompt=system`, `tools=[]`, `mcp_servers={"harness": create_sdk_mcp_server(...)}`, `allowed_tools=["mcp__harness__<name>", ...]`, `setting_sources=[]`, `model=model`, `max_turns=max_turns`, a neutral `cwd` (a temporary directory). Use `ClaudeSDKClient`; when a handler returns `ends_session`, call `client.interrupt()` after the result is returned. Map `ResultMessage` to `SessionResult`: `stop` is `finished` after `ends_session`, `budget` on subtype `error_max_turns`, else `error`; tokens from `usage`; `model_seconds` from `duration_api_ms`. Any SDK exception, or an error result that is not the turn cap, raises `ProviderError` (including rate limits: the runner stops and the command is rerun). `run_session` is synchronous: it wraps the async session in `asyncio.run`.

Before writing, check the current SDK names against `https://code.claude.com/docs/en/agent-sdk/python.md` and `.../custom-tools.md`; the names above are from those pages on 2026-11-30.

- [ ] **Step 1: Write the failing tests** with the SDK entry points monkeypatched by fakes that record the options and replay messages: `test_options_isolate_the_session` (asserts `tools == []`, `setting_sources == []`, the system prompt, the model, `max_turns`), `test_handler_result_reaches_the_model_as_text`, `test_refusal_sets_is_error`, `test_finish_interrupts`, `test_turn_cap_is_budget`, `test_sdk_error_becomes_provider_error`, `test_usage_is_mapped`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.

---

### Task 14: README and the first real runs

**Files:**
- Modify: `method3-harness/custom/README.md` (replace the brief with: what it is, a link to the spec, install, the two run commands, how a run is recorded and copied to `runs/`, how to score it), `method3-harness/README.md` (state of the custom harness)

- [ ] **Step 1: Run the whole suite**: `uv run python -m pytest -q`. Expected: all pass.
- [ ] **Step 2: Rewrite the README** as above. Run commands:

```bash
uv run planharness run ../input/iso_18013_5.pdf --out ~/tpg-custom-qwen --provider ollama --model qwen3.8:27b
uv run planharness run ../input/iso_18013_5.pdf --out ~/tpg-custom-fable --provider claude-code --model claude-fable-5-2
```

- [ ] **Step 3: Two-clause run with `qwen3.8:27b`** (needs the GPU; ask the user before starting): add `--clauses 8.2.1.1,9.2.2.4`. Expected: exit 0, a `plan.json` with test cases, and in `trace/run.md` a share of refused calls low enough that units finish. Read three test cases. If the model cannot drive the tools, stop and report: the fallback of the spec (schema-constrained replies naming the tool) is a change to `providers/ollama.py` only.
- [ ] **Step 4: The same two clauses with `--provider claude-code`** (uses the subscription; ask the user before starting).
- [ ] **Step 5: Report both results to the user.** The full runs are started by the user.
