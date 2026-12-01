# Custom harness (`planharness`)

`planharness` is a harness written for one task: generating a conformance test plan from the text
of a technical standard (here ISO/IEC DIS 18013-5). A harness is a program that lets a language
model work in a loop with tools. This one is built around the testing standards ISO/IEC/IEEE 29119
and ISO/IEC 9646-2 (ITU-T X.291): the process, the records and the rules for deriving tests come
from them.

It answers one question. With the same model, does a purpose-built harness do better than Claude
Code given one prompt (see [`../claude-code/`](../claude-code/README.md))? What the two harnesses
share (input, rules, output format, scoring) is in [`../README.md`](../README.md). The design, with
the reasons for each choice, is in
[`docs/superpowers/specs/2026-11-30-custom-harness-design.md`](docs/superpowers/specs/2026-11-30-custom-harness-design.md).
What each full run showed, and what was changed after it, is in [`docs/versions.md`](docs/versions.md).
This page describes version 2.

## How it works

A run has five phases. The harness runs them in order and checks a gate at the end of each. Inside
a phase, work is split in units. Each unit gets a fresh model session: a system prompt, a packet
(the text of the unit and the records it needs), and tools. The model calls tools until it calls
`finish_unit`, or until it has used 30 turns. A unit gets at most three sessions. What is still open
after that becomes a gap, that is, a recorded reason why something is missing.

| Phase | Agent (unit) | What it does | Complete when |
|---|---|---|---|
| P1 Plan | planner (the whole outline) | Groups clauses into feature sets, gives each its test techniques and a completion criterion, excludes clauses with a reason | Every clause with a normative sentence is in exactly one feature set or excluded |
| P2 Analyse | analyst (one clause) | Records requirements and objects, each with a verbatim quote; sets ICS conditions; records test conditions with a technique | Every normative sentence has a requirement or a gap; every requirement has a test condition or a gap targeting it; every object has a test condition or a gap targeting it (an object of which the text states only the presence may rest on its ICS-derived items) |
| P3 Design | designer (one source, at most 10 coverage items) | Marks coverage items infeasible, writes one test case per feasible item | Every coverage item has a test case, an infeasibility reason or a gap |
| P4 Review | reviewer (a sample per feature set: the first case of each source in turn, three cases in all) | Judges test cases against the clause text | A rejected case goes back to the designer once; rejected twice, it becomes a gap |
| P5 Assemble | code, no model | Writes the plan, the ICS, the report and the run record | Traceability is closed; each feature set's completion criterion is reported beside its coverage |

Who decides what. The harness decides the phases and their order, when a phase is complete, which
coverage items a test condition yields (the technique rules), and whether a tool call is accepted.
The model decides the test strategy (how clauses group into feature sets, and which techniques each
set gets), what to read and record, which technique fits a condition, which coverage items are
infeasible, and the content of every test case. The line matters: if the order of every model call
were fixed in code, this would be the deterministic pipeline of method 2 again.

### Which side is tested

Every requirement and object is recorded from the point of view of one role, the implementation
under test, with a direction: received, produced or internal. A tester can send anything to an
implementation, but can only observe what it produces. The coverage items follow from that:

| Source | Items derived |
|---|---|
| Received | A valid value is accepted; an invalid one (a wrong class, a value outside a bound, a broken rule) is detected |
| Produced or internal | Each class, bound and rule is checked on what the implementation produces. Nothing invalid is addressed to it |

What a receiver must do with invalid data is tested only from the requirements and objects recorded
as received by that receiver.

An object also gets one item for each attribute the text states (type, value domain, size), whatever
technique the analyst then picks. A property between two objects is recorded with the `relation`
technique, which is allowed in every clause.

## Standards used

| Standard | What it gives the harness |
|---|---|
| ISO/IEC/IEEE 29119-2:2013 | The process: the test strategy (TP5) and the design activities (TD1 to TD4), which become the phases and gates |
| ISO/IEC/IEEE 29119-3:2013 | The records and their mandatory fields: feature set, test condition, coverage item, test case |
| ISO/IEC/IEEE 29119-4:2015 | The technique rules (equivalence partitioning, boundary values, syntax, decision table, state transition, scenario) and the definition of coverage: covered items over identified items |
| ISO/IEC 9646-2 (ITU-T X.291) | The conformance method: the Implementation Conformance Statement, the four test groups, the minimum coverage rules |

### The ICS method

An Implementation Conformance Statement (ICS) is a list of questions put to the supplier of an
implementation. A question exists only where the standard leaves the implementation a choice. Each
item has a status: `o` optional, `o.n` optional with at least one of group n, `c` conditional. A
mandatory element gives no item: it is tested on every implementation. Items are asked per role (for
ISO/IEC 18013-5: mDL, mDL reader, issuing authority).

| Found in the standard | ICS item |
|---|---|
| An object whose presence is optional | "X is present", yes or no, status `o` |
| An object whose presence is conditional | The same, status `c`, with its condition |
| A requirement granting an option (`may`, `should`, `should not`) | "The implementation does X", yes or no, status `o` |
| A set of alternatives of which at least one is required | One item per alternative, status `o.n`, same group |
| A value left to the implementation (a time-out, a size) | A value item: the supplier states the value, and it becomes a test input |

An item needs a role: when roles are declared, a source that leaves a choice is refused without one.
For an optional object, the case that checks its absence is a valid-behaviour case: an option not
taken is conforming.

A test case's `ics_selection` lists the ICS items that must be answered yes for it to apply; an id
prefixed with `!` (used by the cases that check an `absence`) means the case applies when that item
is answered no.

### Tailoring

The harness claims tailored conformance to 29119, and says so in `output/report.md`:

- Test sets and test procedures (activities TD5 and TD6) are not produced. The common plan format
  and the scoring stop at test cases.
- Stakeholder approvals are replaced by the gates.
- Priority comes from the modality (`shall` gives high by default), not from a risk analysis.
- Coverage is designed coverage: the standard counts executed test cases, and nothing is executed
  here. An item counts as covered when it has a test case that was not rejected.

## Install and test

From this directory:

```bash
uv sync
uv run python -m pytest -q
```

Use `uv run python -m pytest`, not `uv run pytest`: the second form does not put the package on the
path here. The tests use a scripted model and a small invented document. They need no GPU, no
Ollama and no login.

## Running it

```bash
uv run planharness run ../input/iso_18013_5.pdf --out ~/tpg-custom-qwen --provider ollama --model qwen3.8:27b
uv run planharness run ../input/iso_18013_5.pdf --out ~/tpg-custom-fable --provider claude-code --model claude-fable-5-2
```

| Option | Meaning |
|---|---|
| `PDF` (argument) | The standard to read. It is the only source of the run. |
| `--out DIR` | The run directory. Required. Journal, outputs and trace are written there. |
| `--provider` | `ollama` (default) or `claude-code`. See below. |
| `--model` | The model name. Default `qwen3.8:27b` for `ollama`, `claude-fable-5-2` for `claude-code`. |
| `--reviewer-model` | A different model for the reviewer, with the same provider. Default: the main model. |
| `--parallel N` | Work on N analyse or design units at the same time. Default 1. The plan does not depend on N. Useful when the provider serves several requests at once (Claude Code); leave it at 1 for a server that answers one request at a time, where it only makes each session slower. |
| `--clauses` | Comma-separated clause ids, for a partial run, for example `8.2.1.1,9.2.2.4`. Each id selects that clause and all its sub-clauses (`8.2` selects `8.2`, `8.2.1`, `8.2.1.1`...). Only the units and the planner's outline are restricted: `read_clause` and `search_standard` still see the whole document. An id that matches no clause is an error (exit 2). Default: all clauses. |

Two environment variables are read by the `ollama` provider:

- `OLLAMA_HOST`: the address of the Ollama server. Default: the one the Ollama client uses.
- `PLANHARNESS_NUM_CTX`: the context window requested per call. Default 32768.

Keep `--out` outside the repository. The run directory holds text of the standard, which must not
be committed, and a directory inside the repository would also pick up its `CLAUDE.md`.

Running the same command again on the same `--out` resumes a stopped run. The journal is replayed
and the run continues at the first unfinished unit. A restart is counted in `trace/run.md`.

On success the command exits 0 and prints the counts and the paths of `plan.json` and `report.md`.
If the provider fails (outage, login), the session is recorded as stopped on an error and retried
after 30, 60, 120, 240 and 480 seconds; such a session does not count against the unit's three. If
the fifth retry fails too, the command exits 1 and keeps the journal. If the plan ends with no
feature set, it exits 1, keeps the journal and writes no output. If the traceability gate fails at
the end, it exits 1 with the errors and writes no output. Progress lines are printed as they come.

## Providers

| Provider | How it runs a session | What differs |
|---|---|---|
| `ollama` | The harness runs the loop itself: one plain chat call per turn with the tools, `num_ctx` and thinking set on each request. Tool calls go through the harness's handlers. Old tool results are replaced by a stub when a prompt passes 60 % of the window; past 85 %, the session ends on the budget after that reply's tool calls, and a fresh session continues the unit. | Turn handling and context trimming are the harness's. |
| `claude-code` | The Claude Agent SDK drives the installed Claude Code. The harness's system prompt replaces Claude Code's, its built-in tools and its settings, `CLAUDE.md`, skills and hooks are off, and the harness's tools are registered as in-process tools. An accepted `finish_unit` interrupts the session. | Turn handling and context management inside a session are Claude Code's. Its cost is an estimate at API prices. |

Everything above the provider is the same for both. The two differences in the right-hand column
must be stated with any result.

`claude-code` uses the locally installed Claude Code and its stored login, through the Claude Agent
SDK. The Claude Code documentation recommends API-key authentication for SDK use, and says plan
limits assume ordinary, individual usage. Running this on a subscription is therefore the user's
decision.

A third provider, `scripted`, replays a list of tool calls. It is the stand-in used by the tests and
cannot be chosen on the command line.

## What a run writes

```
<out>/
  work/journal.jsonl   append-only record of every accepted tool call and phase event; resume replays it
  output/plan.json     the plan, in the common format of ../claude-code/README.md
  output/model.json    what the common format has no field for: feature sets, test conditions, roles
  output/ics.json      the ICS proforma, one list of items per role
  output/report.md     counts, coverage per feature set and technique, gaps, the tailoring statement
  trace/run.md         provider, model, wall times, sessions, turns, tokens, model time, calls accepted and refused, restarts
  trace/events.jsonl   every model reply, tool call and tool result, in order (append-only, never read back)
```

Every journal entry carries its UTC time. `trace/run.md` gives the start (first entry), the end
(last entry) and the elapsed time; the time per phase (from the start of its first session to the
end of its last); each restart with the idle time before it; the sessions that stopped on a provider
error and the total time waited before retries; the model time summed over sessions; and the time
the outputs were written. In `trace/events.jsonl`, replies and tool results are cut at 2,000
characters and tool-call arguments are kept in full.

## Recording and scoring a run

A directory outside the repository is not a record. Copy the run directory to
`runs/<provider>-<model>-<date>/` in this directory (ignored by git: it holds text of the standard):

```bash
cp -r ~/tpg-custom-qwen runs/ollama-qwen3.8-27b-2026-12-01
```

Score `output/plan.json` with the evaluation scripts of
[`../../method2-deterministic/tools/eval/`](../../method2-deterministic/tools/eval/), run from
outside. Nothing is imported from method 2. Results go into the "Method 3" section of
`../../docs/article/experiments.tex`.

## Limits

- Heading detection needs the document to start at clause "1" (a clause "0" is also accepted). It
  works best when headings are bold or larger than the body text. Without that signal, it falls
  back on the numbering alone.
- Alternatives ("at least one of") and implementation-defined values in the ICS exist only if the
  model notices them and calls `set_ics_group` or `set_ics_value`. The harness cannot find them.
- The review samples three test cases per feature set, taking the first case of each source in
  turn (sources in the order they were recorded). It is a sample, not a full audit.
- The technique rules overlap with the derivation stage of method 2. The difference is that here
  the model sets the strategy, works in a loop with tools inside each unit, and is reviewed by
  another agent.
