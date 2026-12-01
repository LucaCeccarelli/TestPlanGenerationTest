# Custom harness for conformance test plan generation: design

Date: 2026-11-30. Status: approved by the user on 2026-11-30.

## Intent

Method 3 of the article gives the task (a conformance test plan from the text of ISO/IEC DIS
18013-5) to an agentic harness. So far the harness is Claude Code, a general-purpose one, driven by
a single prompt. This design is a second harness, written for this task only, to answer one
question: **with the same model, does a harness built around the testing standards produce a better
plan, at lower cost and with fewer operator interventions, than a general-purpose harness?**

The user's requirement is that the harness has the testing standards at its core: the process and
documents of ISO/IEC/IEEE 29119 and the conformance methodology of ISO/IEC 9646-2 (ITU-T X.291),
including the generation of the Implementation Conformance Statement (ICS) and the rules that follow
from it.

## Goals

- A run on `qwen3.8:27b` (Ollama) and a run on `claude-fable-5-2` (through the installed Claude
  Code) that each reach a complete plan with no operator intervention, with the same harness.
- A plan whose every item traces back to a verbatim quote of the standard, through the chain 29119
  prescribes.
- The same `output/plan.json` format, rules and scoring as the Claude Code harness
  (`../../README.md`), so that the harness is the only variable.
- A run record written by the harness itself: wall time, model time, tokens, tool calls accepted
  and refused, gaps.

## Non-goals

- Executing tests, or writing test code.
- Test sets and test procedures (29119-2 activities TD5 and TD6). See "Tailoring".
- Model providers other than the two below (Ollama, Claude Code) in the first version.
- Parallel sub-agents. One GPU serves one request at a time.

## Anti-goals

- **Becoming method 2.** If the order of every model call is fixed in code, this is the
  deterministic pipeline again. The line is drawn under "Who decides what".
- **Tuning to the ground truth.** No rule, prompt or threshold may be derived from ISO/IEC TS
  18013-6 or from a score. Rules come from 29119 and X.291 only, with the clause cited in the code.
- Sharing or importing code from the other methods (repository rule). Rules that method 2 also
  implements are re-implemented here from the standards.

## Standards used

Editions on disk (`/home/luca/Documents/ISO-IEC-IEEE-29119/`) do not form one set. This design uses
the coherent one: **29119-2:2013** (process), **29119-3:2013** (documentation), **29119-4:2015**
(techniques). X.291 (04/1995) clause 10 is taken from method 2's research note, which quotes it.
[My call; the user was asked and did not object.]

| Standard | What it becomes |
|---|---|
| 29119-2 cl. 7.2.4 (TP5) | The test strategy the planner writes: feature sets, techniques, completion criteria |
| 29119-2 cl. 8.2.4 (TD1–TD4) | The phases of a run and the gate at the end of each |
| 29119-3 cl. 7.2, 7.3 | The record types of the store and their mandatory fields |
| 29119-4 cl. 5.2, 6.2 | The technique rules: test condition → coverage items, and coverage = covered / identified |
| X.291 cl. 10.2–10.4 | ICS proforma, four test groups, minimum coverage rules |

## Who decides what

- **The harness decides**: the phases and their order; when a phase is complete (gates); which
  coverage items a test condition yields (technique rules); whether a tool call is accepted.
- **The model decides**: the test strategy (how clauses group into feature sets, which techniques
  and completion criterion each gets); inside a unit, what to read, which tools to call and in what
  order, when the unit is done; which requirements, objects and test conditions a clause contains;
  whether a coverage item is infeasible; the content of every test case; what the reviewer accepts.

Method 2 fixes one model call per stage and per source. Here the model works in a loop with tools
inside each unit, sets the strategy, and is reviewed by another agent.

## Architecture

```
PDF ─► ingest ─► P1 plan ─► P2 analyse ─► P3 design ─► P4 review ─► P5 assemble ─► output/plan.json
       (code)    planner     analyst       designer     reviewer     (code)         output/ics.json
                 1 session   per clause    per source   per sample                  output/report.md
                     └───────────── store (journal on disk) ─────────────┘          trace/run.md
```

### Store

An append-only journal (`work/journal.jsonl`): one line per accepted tool call and per phase event.
The in-memory state is rebuilt by replaying it, so a restart resumes at the first unfinished unit
with no operator. Record types and their fields follow 29119-3:2013:

- `FeatureSet` (7.2.4): id, objective, priority, strategy (techniques, completion criterion),
  clause ids.
- `Requirement`, `TestObject`: the test basis items, each with clause id and verbatim quote. They
  carry every field the common plan format gives them (requirement: name, text, modality,
  conditions, applies_when; object: name, kind, direction, presence, condition, type, value_domain,
  size, relations), supplied by the model through `record_requirement` and `record_object`, so the
  scorer receives what it receives from a Claude Code plan. Fields the clause does not state are
  given as null: required in the schema, but nullable. A coverage item's `purpose` is written by
  the harness from the technique rule. [My call.]
- `ICSItem` (X.291, 9646-7): id, source id, role, feature, kind (support or value), status (`o`, `o.n`
  with its group, `c` with its condition and the item it depends on).
- `TestCondition` (7.2.5): id, description, priority, source id, technique, technique parameters.
- `CoverageItem` (7.3.4): id, description, priority, test condition id, check, group, feasible,
  infeasibility reason.
- `TestCase` (7.3.5): id, objective, priority, coverage item id, preconditions, inputs, steps,
  expected result, pass criteria, ICS selection (the ICS items that must be supported).
- `Gap`: source or clause, stage, reason.

Priority is high, medium or low and is set by the model from the modality (shall → high by default).

### Ingest (code, no model)

PyMuPDF text, split into clauses by numbered headings accepted in reading order; tables kept as
rows. For each clause, the sentences holding a modal verb (shall, shall not, should, should not,
may) are listed: this is the checklist the analyst must clear.

### The loop

Each unit runs in a **fresh session**: system prompt (role, rules, tools), a packet (the unit's
text and the records it needs), then the model calls tools until it calls `finish_unit` or its
budget runs out. A turn is one model reply, which may hold several tool calls; the budget is 30
turns. When it runs out with gate items still open, the unit continues in a new fresh session whose
packet shows what is already recorded, provided the last session recorded at least one item; a unit
gets at most three sessions, after which its open items become gaps. A restart of the command after
an outage is counted in the run record as a restart, separately from operator interventions that
change what the model is told (there should be none). [My call.]

Units are sized to fit: the planner's packet is the outline only (clause number, title, number of
normative sentences), not the text; a designer unit is at most ten coverage items of one source. Old tool results are replaced by a one-line stub when the session
passes 60 % of the context window. With `ollama`, when a reply's prompt passes 85 % of the window,
the session ends on the budget once that reply's tool calls are executed, and the next session's
packet shows what is recorded. Nothing is carried from one unit to the next except the store.

A provider error (an outage, a lost login) does not end the run at once. The failed session is
journalled with stop `error` and the same session is retried after waits of 30, 60, 120, 240 and
480 seconds, each journalled. After the fifth retry the error ends the command, and rerunning it
resumes. A session that stopped on an error does not count against the unit's three sessions.

Thinking stays enabled. Calls are plain HTTP requests with a long timeout, not streams, so a long
silent reply cannot be cut by a watchdog. Each test case is its own tool call, so no reply has to
hold more than one case.

### Provider adapter

The harness never talks to a model directly. It hands one session to a provider:

```python
@dataclass
class Tool:
    name: str
    description: str
    schema: dict                            # JSON Schema, every field required
    handler: Callable[[dict], ToolResult]   # the harness's validation; runs in the harness

@dataclass
class ToolResult:
    text: str
    is_error: bool = False
    ends_session: bool = False              # set by an accepted finish_unit

@dataclass
class SessionResult:
    stop: Literal["finished", "budget", "error"]
    turns: int
    input_tokens: int
    output_tokens: int
    model_seconds: float
    error: str | None

class Provider(Protocol):
    def run_session(self, system: str, packet: str, tools: list[Tool], max_turns: int,
                    on_event: Callable[[Event], None]) -> SessionResult: ...
```

`on_event` receives every model reply, tool call and tool result, so the trace has the same shape
whatever the provider. Providers are registered by name and chosen on the command line
(`--provider ollama --model qwen3.8:27b`, `--provider claude-code --model claude-fable-5-2`); a
model can also be set per agent role (`--reviewer-model`), which defaults to the main one.

| Provider | How it runs a session |
|---|---|
| `ollama` | The loop is ours: native chat call with tools, `num_ctx` and thinking set per request; tool calls executed through the handlers; old tool results stubbed past 60 % of the window |
| `claude-code` | The Claude Agent SDK for Python drives the installed Claude Code with its stored login. Our system prompt replaces its own; built-in tools are off (`tools=[]`); user and project settings, `CLAUDE.md`, skills and hooks are off (`setting_sources=[]`); the handlers are registered as in-process tools; `max_turns` is the budget; an accepted `finish_unit` interrupts the session |
| `scripted` | Replays a list of tool calls, for the tests |

Everything above this boundary is identical for every provider. Below it, two things differ and
must be stated with the results: with `claude-code` the turn handling and the context management
inside a session are Claude Code's, and its cost is an estimate at API prices. The same approach
(the CLI with its tools disabled and the harness's tools bridged in) is used by LearnHarness.

Policy note: the Claude Code documentation says developers using the Agent SDK "should use API key
authentication" and that plan limits "assume ordinary, individual usage". Running a personal
harness on one's own subscription is not explicitly approved; it is the user's decision.

### Phases and agents

| Phase | Agent, unit | What happens | Gate |
|---|---|---|---|
| P1 Plan (TP5, TD1) | planner, whole outline | Groups clauses into feature sets; gives each its techniques and completion criterion; excludes clauses with a reason | Every clause with a normative sentence is in exactly one feature set or excluded |
| P2 Analyse (TD2, ICS) | analyst, one clause | Records requirements and objects; the harness derives an ICS item for each; the model sets conditional status; records test conditions with a technique | Every checklist sentence has a requirement or a gap; every requirement has a test condition or a gap targeting it; every object has a test condition, a gap targeting it, or at least one ICS-derived coverage item |
| P3 Design (TD3, TD4) | designer, one source | The harness enumerates coverage items; the model marks infeasible ones and writes one test case per feasible item | Every coverage item has a test case, an infeasibility reason, or a gap |
| P4 Review | reviewer, a sample per feature set | Judges cases against the clause text: grounded, actionable, expected result correct | A rejected case goes back to the designer once, with the defect; rejected twice, it becomes a gap |
| P5 Assemble | code | Exports the plan, the ICS proforma, the coverage report | Closed traceability; each feature set's completion criterion reported beside the coverage |

The reviewer never reviews in the session that wrote the case, and it is the only backward edge.

### Tools

| Tool | Agent | Refused when |
|---|---|---|
| `read_clause(id)`, `search_standard(text)` | all | unknown id |
| `declare_role(name, description)`, `define_feature_set(...)`, `exclude_clause(id, reason)` | planner | a clause is already assigned; unknown technique |
| `record_requirement(...)`, `record_object(...)` | analyst | quote not verbatim in the clause (whitespace aside); vocabulary; a role the planner did not declare |
| `set_ics_condition(source_id, condition, depends_on)`, `set_ics_group(source_ids, group)`, `set_ics_value(source_id, what)` | analyst | unknown source; a group of one |
| `record_test_condition(source_id, technique, parameters)` | analyst | technique not in the feature set's strategy; parameters incomplete for the technique |
| `mark_infeasible(coverage_item_id, reason)` | designer | empty reason |
| `write_test_case(coverage_item_id, ...)` | designer | empty field; expected result equal to a step; item already has a case |
| `accept_case(id)`, `reject_case(id, defect)` | reviewer | empty defect |
| `record_gap(target, reason)`, `finish_unit()` | all | `finish_unit` while the unit's gate items are open: the reply lists them |

Every schema field is required. A refusal says what to change. Tool results are short: ids and
counts, not echoes of the input.

### Technique rules (29119-4:2015, X.291 10.4)

A test condition names a technique and its parameters; the harness enumerates the coverage items.

| Technique | Parameters | Coverage items | `check` in plan.json |
|---|---|---|---|
| Equivalence partitioning (5.2.1) | valid and invalid partitions | one per partition | `value_valid`, `value_invalid` |
| Boundary value analysis (5.2.3), two-value | ordered bounds | on each boundary and just outside | `boundary_min`, `boundary_max`, `boundary_outside` |
| Syntax testing (5.2.4) | a formal definition in the clause | one option per alternative, one mutation per rule | `encoding_valid`, `encoding_invalid` |
| Decision table (5.2.6) | conditions | all true, then each one false | `condition_true`, `condition_false` |
| State transition (5.2.8), 0-switch | states, valid and invalid events | one per valid transition, one per invalid event | `nominal`, `inopportune` |
| Scenario (5.2.9) | main and alternative scenarios | one per scenario | `nominal`, `negative` |
| Requirement (X.291 10.3.5) | none | the obligation met, and violated | `nominal`, `negative` |

### ICS method

An ICS item is a question put to the supplier of an implementation, and exists only where the
standard leaves the implementation a choice. Statuses follow ISO/IEC 9646-7: `m` mandatory, `o`
optional, `o.n` optional with at least one of group n, `c` conditional.

| Found in the standard | ICS item | Derived by |
|---|---|---|
| Object with presence optional | "X is present / supported", yes or no, status `o` | harness, from `presence` |
| Object with presence conditional | the same, status `c`, with its condition; when the condition is another option, it names that ICS item | harness; the model links the condition |
| Requirement granting an option (`may`, `should`, `should not`) | "the implementation does X", yes or no, status `o` | harness, from `modality` |
| A set of alternatives of which at least one is required (cipher suites, curves, transports) | one item per alternative, status `o.n`, same group | the model, with `set_ics_group` |
| A value left to the implementation (a time-out, a size) | a value item: the supplier states the value, which becomes a test input | the model, with `set_ics_value` |
| Object with presence mandatory, requirement with `shall` or `shall not` | none: tested on every implementation | |

Every item carries the **role** it is asked of (for ISO/IEC 18013-5: mDL, mDL reader, issuing
authority), and the proforma is written per role. Informative clauses and annexes yield no item.

What the ICS drives:

- one `capability` coverage item per ICS item: what is declared supported is verified to be there
  (X.291 10.4 a);
- `presence` for a mandatory object, tested on every implementation, and `absence` for an optional
  or conditional one when it is declared unsupported;
- the **ICS selection** of a test case: every case derived from a source tied to an ICS item names
  that item, and is not applicable when the item is answered no. A case with no selection runs on
  every implementation;
- for an `o.n` group, each alternative is its own source and ICS item, so each is tested;
- values valid in the standard but outside what the ICS declares are not tested (X.291 10.4).

Basis and disclosure. The statuses and the rules above come from ISO/IEC 9646-7 and X.291. The
reach was checked against the example data on 2026-11-30, at the user's request, which means the
ICS annex of ISO/IEC TS 18013-6 (the ground truth) was read: 126 statements (81 mDL, 41 reader, 4
certificates), none about a mandatory element or a plain obligation; 595 of the 907 official cases
carry a profile that quotes them. On the existing extractions of part 5, "one item per source"
gives 1,683 to 1,989 items and "optional and conditional objects plus `may`" gives 282 to 374. The
first draft of this design (items for every object with a stated presence) was narrowed after that
reading. The article must say so; no count from part 6 is used as a target or a threshold.

X.291 10.3.2 holds by construction: one invalid variation per coverage item. An infeasible
item is kept, with its reason, and reported as a gap (X.291 10.3.6); coverage is computed both
counting and discounting infeasible items (29119-4 6.1).

Groups (X.291 10.2.1): `capability`; `valid_behaviour` for valid-side items; `invalid_behaviour`
for invalid-side items; `inopportune_behaviour` for invalid events.

### Outputs

- `output/plan.json`: the common format. `TestCondition` and `FeatureSet` have no field there and
  are kept in `output/model.json`; a coverage item's `source_id` is its requirement or object.
- `output/ics.json`: the ICS proforma.
- `output/report.md`: counts; per feature set and technique, coverage = items with a test case /
  items identified, against the completion criterion; gaps; the tailoring statement.
- `trace/run.md`: model; start, end and elapsed wall time from the journal's timestamps, time per
  phase, restarts with the idle time before each, waits after provider errors; model time, tokens,
  calls accepted and refused per tool, units over budget, sessions that stopped on an error.
- `trace/events.jsonl`: every event the provider reports (model replies, tool calls, tool
  results), one JSON object per line with its time, phase and unit. Replies and tool results are
  cut at 2,000 characters; tool-call arguments are kept in full. The harness only appends to it.

## Tailoring (29119-2 cl. 2.1.2, 29119-3 cl. 2.2)

Tailored conformance, recorded in `report.md`: TD5 (test sets) and TD6 (test procedures) are not
performed, because the common plan format and the scoring stop at test cases; stakeholder approval
steps are replaced by the gates; risk-based priority is reduced to the modality. Coverage is
*designed* coverage: the standard counts executed test cases, and nothing is executed. [My call.]

## Constraints and choices

- Python, `uv`, its own `pyproject.toml` in `custom/`; dependencies: `ollama`, `claude-agent-sdk`,
  `pydantic`, `pymupdf`, `pytest`. [My call.]
- Model interface: see "Provider adapter". [Asked for by the user.]
- Context window requested per call (`num_ctx`), 32,768 tokens by default. [My call.]
- No wall-time ceiling is built in. The run record gives the totals, and the comparison with the
  Claude Code run of the same model (107 hours elapsed, 77 hours of model time) is made on them.
  [My call, to be confirmed.]
- Package `planharness`, command `planharness run PDF --out DIR [--model M] [--clauses 7.1,7.2]`;
  rerunning the command on the same `DIR` resumes. [My call.]

## Approaches considered

- **A. Gated process (chosen by the user).** Phases and gates in code, the model free inside a
  unit. Addresses each failure of the qwen run under Claude Code: stops, compactions, over-long
  replies, a plan that ignored the format's organisation.
- **B. Lead agent.** One model plans the run and spawns sub-agents; the harness only validates.
  Closest to Claude Code, and likely to repeat the same failures with a small model.
- **C. Claude Code plus custom tools.** Least work, but not a harness of our own, and the loop
  problems remain.

## Risks

- `claude-code` on a subscription may be throttled over several hundred sessions; the provider
  backs off and resumes, and the run record counts the waits.
- `qwen3.8:27b` may call tools unreliably under Ollama. The first milestone is a run on two
  clauses; if the model cannot drive the tools, the fallback is schema-constrained JSON replies that
  name the tool, with the same validation.
- The GPU is shared and not always available. Everything except the real runs is tested with a
  scripted fake model.
- The technique rules overlap with method 2's derivation. The article must state the difference
  given under "Who decides what".

## Testing

- Technique rules and gates: pure functions, unit-tested.
- Tools: each refusal case tested.
- Loop, resume and phases: tested end to end on a small fixture document with a scripted model.
- One real run on two clauses before the full run.

## Left to the builder

Prompt wording; the heading grammar of ingest; the sample size of the review (default: 3 cases per
feature set); the exact text of refusals; module boundaries inside the package.
