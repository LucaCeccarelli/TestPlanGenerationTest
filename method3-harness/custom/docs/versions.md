# Versions of the harness: what each run taught

One section per version: what was run, what the results showed, what was changed and why. The
figures come from the run folders under `runs/` (ignored by git) and from the evaluation scripts of
method 2.

A rule for every change: it must be justified by the testing standards or by a general property of
conformance testing, not by the score it gives on one test suite. The official suite (ISO/IEC TS
18013-6) is the ground truth of the evaluation. It was read here to learn how a conformance suite is
built, and each lesson is written below in a form that does not name the standard under test. This
reading must be disclosed with any result of version 2 or later.

## Version 1

Run: `runs/claude-code-claude-fable-5-2-2026-11-30/`, model `claude-fable-5-2` through Claude Code,
the whole of ISO/IEC DIS 18013-5.

### Results

| Measure | Value |
|---|---|
| Clauses analysed | 64 of 260 (those with a normative sentence in a normative clause) |
| Requirements, objects | 377, 532 |
| Coverage items | 3,275, of which 702 declared infeasible |
| Test cases | 2,573 (5.9 steps on average) |
| ICS items | 215 |
| Sampled cases rejected by the reviewer | 5 of 39, all accepted after one rewrite |
| Tool calls refused | 5 of 7,561 |
| Model time | 8.6 h in 1,001 sessions; 3.5 million output tokens |
| Structural match | 213 of 747 scorable official cases (28.5 %) |

Claude Code with the same model and one prompt: 216 of 747 (28.9 %), in 2.5 hours of model time.
The purpose-built harness was more reliable (no restart, no failed session) but not better on this
measure. The two plans match different cases: 96 in common, 333 together.

### Defects found, with their cause

**D1. Invalid items addressed to the producer (the main defect).**
668 of the 702 infeasible items asked for an invalid behaviour. 445 of the 532 objects were recorded
as produced by the implementation under test, and the technique rules still derived "rejects an
invalid value" items for them. The designer was right to refuse them: a tester cannot inject an
invalid value into the implementation that produces that value. 184 more came from requirements on
the implementation's own output, for which the rule "a violation is detected" has no stimulus.

**D2. One technique per object, so one check family per object.**
521 of the 532 objects had exactly one test condition. An object with a type and a value domain got
encoding items or value items, never both. 322 objects had a stated type, 306 a value domain and 63
a size, and none of these attributes produced an item by itself. Of the unmatched official cases,
267 name an object the plan has but with no check of the family needed (61 encoding, 21 size, 13
value domain among the produced objects).

**D3. D1 and D2 together explain the encoding result (23 of 117).**
A syntax condition with rules and no alternatives gave only "rejects a violation of the rule" items.
For a produced object these were all infeasible, so the object ended with no encoding check at all.

**D4. No consistency item.**
The rules had no way to state a property between two objects, so no item carried the `consistency`
check: 0 of 55 official cases matched in the consistency and reuse families. (The evaluation scores
the reuse family through the `consistency` check too; the `reference` check is not scored.)

**D5. "Absent" treated as an error.**
For an optional object the rules derived an absence item in the invalid-behaviour group. 61 were
declared infeasible with the same reason: leaving out an optional element is allowed, so there is no
violation to detect.

**D6. ICS items without a role.**
21 of the 215 ICS items had no role. An ICS item is a question put to the supplier of one kind of
implementation, so an item without a role cannot be asked of anyone.

**D7. Units run one after the other.**
919 design sessions of about 25 seconds each, 7.3 of the 8.6 hours. The units are independent.

### What the official suite shows about method

Read as an example of a suite written by practitioners in the ISO/IEC 9646 style. Each point is a
general practice.

1. **Cases are grouped by implementation under test.** Every case names the one kind of
   implementation it tests, and the tester plays every other role.
2. **What an implementation produces is inspected; what it receives is varied.** For a produced
   structure the cases make the implementation produce it by a valid stimulus, then verify its
   encoding, its values, the number and order of its elements, and that nothing unspecified is
   present. Invalid data appears only in cases whose implementation under test is the receiver:
   the tester builds a valid message, breaks one thing in it, sends it, and checks the reaction the
   standard requires.
3. **One property per case.** For one field there are separate cases for presence, encoding, value
   and size, each with its own verdict.
4. **Shared checks are written once.** Generic encoding checks form a common group, and other cases
   cite them as preconditions ("the structure passed all the common encoding cases").
5. **Preconditions chain the cases.** A case on a field assumes the case on its presence passed.
6. **Selection is by the ICS.** A case carries the profile under which it applies, and inputs are
   taken from what the supplier declared ("all data elements indicated as present in the ICS").
7. **Many cases are about relations between objects**: equal to a value elsewhere, unique among a
   set, in a given order, derived from another field.

Version 1 already did points 1 (roles), 3 in part, and 6. It did not do 2 and 7. Points 4 and 5 are
not done in version 2 either (see below).

## Version 2

Changes made after version 1. Each names the defect it answers and its justification.

| Change | Defect | Rule now applied | Justification |
|---|---|---|---|
| Items depend on the side of the source | D1, D3 | A received source: a valid value is accepted, an invalid one is detected. A produced or internal source: each class, bound and rule is checked on the output, and it gets no invalid-behaviour item. | X.291: the tester controls what the implementation receives and observes what it produces. |
| `direction` on requirements | D1 | The analyst states whether a requirement obliges the role to handle something it receives, or constrains what it produces. A duty of a role to verify what another role produced is recorded as its own source, with direction received. | Same. |
| One conformity item per stated attribute | D2 | An object with a stated type, value domain or size gets one item for each, with no test condition needed. An object with such an attribute must still get a test condition or a gap. | 29119-4: coverage items come from the test model; a stated property left without an item is not covered. |
| Technique `relation` | D4 | Parameters `related` and `rule`; yields a `consistency` item (and an invalid one on the receiving side). Allowed in every clause, like `requirement`. | A property between two objects is a test condition like any other; the plan format already has the check. |
| Absence is valid behaviour | D5 | The absence item of an optional object is nominal: the output is valid without it, or the input is accepted without it. | An option not taken is conforming (9646-7 status `o`). |
| ICS item needs a role | D6 | When roles are declared, a source that gives an ICS item is refused without a role. | 9646-7: an ICS is filled by the supplier of one implementation. |
| `--parallel N` (optional, default 1) | D7 | N analyse or design units at the same time. Results do not depend on N. | Cost only. Leave it at 1 on a server that serves one request at a time. |

Not changed, on purpose:

- **Size family** (2 of 53 in version 1, 1 of 53 for Claude Code). The size attribute now gives an
  item (change 3), which is general. Nothing was tuned further.
- **The `reference` check.** The evaluation does not score it and no general rule for deriving it
  was found.
- **Shared checks and chained preconditions** (points 4 and 5 above). Good practice, but a larger
  change: a case would need to cite other cases.
- **Informative annexes** stay out of the plan.

Known side effects to watch in the next run:

- More items per object: about 690 baseline items would have been added to version 1. Some repeat
  what a syntax or partition condition already gives. Precision must be measured, not assumed.
- 267 unmatched official cases name a data item that no object of the plan is named after, and 93
  ask for a behaviour of an object that the plan only has as data. Neither was addressed.

### An idea tried and removed: invalid items addressed to the receiving role

The first draft of version 2 added a `counterpart` field (the role that receives what the source's
role produces) and derived, for a produced source, one invalid-behaviour item addressed to that
counterpart. A two-clause trial (`claude-haiku-5-5`, clauses 9.2.2.4 and 8.2.1.1.1) showed it does
not work: 34 of 86 items were declared infeasible, and about 26 of them were these items. The
reasons were of two kinds. The clause that defines a structure does not say what a receiver must do
with an invalid one. And the analyst, working on one clause, often named the wrong receiver (the
role that stores the data, not the one that verifies it).

Lesson: a standard states the duties of a receiver in the receiver's own clauses ("the reader shall
verify..."). Those sentences are recorded as requirements with direction received, and they are the
right and only source of invalid-behaviour tests. The field and its items were removed.

After the removal, the same trial gave 152 coverage items, 10 of them infeasible (6.6 %, against 40 %
before the removal and 21 % in version 1), and 142 test cases, in 6.5 minutes with `--parallel 4`.
All 44 sources of these two clauses were recorded as produced, so the trial had no invalid-behaviour
item; whether the receiver's clauses now give them is for the full run to show. Four of the ten
infeasible items had a purpose too vague to test ("Check that ES384 is met"): the item of the
`requirement` technique now states the whole requirement, not its short name.

### Where the invalid-behaviour tests now come from

The official unhappy-flow cases (165 of 907) test the receiver: 113 the reader, 52 the mDL. They
cite the clauses where a role verifies what it receives (issuer data authentication, reader
authentication, signatures, session set-up, error codes). In the input document these are, among
others, 9.2.2.3, 9.2.4.4, 8.2.1.1.2.3 and 9.3.2. Two trials on these clauses checked that version 2
still gives invalid items there, and led to two more rules:

| Rule | Why |
|---|---|
| A received requirement can list its `violations`; each gives one invalid item | One verification sentence was giving a single "a violation is detected" item, where a suite has one case per way the input can be wrong (X.291: one variation per case). |
| A permission (`may`) gives no invalid item | A permission cannot be violated. Both such items were declared infeasible in the trial. |

Last trial (clauses 9.2.2.3 and 9.2.4.4, `claude-haiku-5-5`): 58 items, 3 infeasible, 6 invalid-
behaviour items, 5 of them with a test case, all from requirements recorded as received by the
verifying role. The smaller model listed one violation per requirement at most; whether a stronger
model lists more is for the full run to show.

One weakness seen and left alone: in 8.2.1.1.2.3 the model recorded each status and error code as an
object, and 22 of their 41 items were infeasible because the text does not say what makes the
implementation return each code. This is a statement about the text, and it was the smaller model's
modelling; nothing was changed for it.

### Results

No full run yet. The trial figures above come from two clauses and a smaller model; they check that
the rules work, not the score.
