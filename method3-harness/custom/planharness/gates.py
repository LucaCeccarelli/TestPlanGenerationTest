"""What is still open in a unit (spec: phase table, Gate column) and the traceability check."""
from typing import Literal

from .ingest import find_quote
from .models import Clause, CoverageItem, TestCase, TestObject
from .store import Store

BATCH = 10  # coverage items per designer unit
REVIEW_SAMPLE = 3  # reviewed cases per feature set


def batch_items(store: Store, unit: str) -> list[CoverageItem]:
    """Unit "<source id>#<n>": the n-th slice of BATCH of all the source's items, in store order."""
    source_id, n = unit.rsplit("#", 1)
    items = [i for i in store.coverage_items.values() if i.source_id == source_id]
    return items[(int(n) - 1) * BATCH:int(n) * BATCH]


def review_sample(store: Store, feature_set_id: str) -> list[TestCase]:
    """The first case of each source in turn (sources in store order), then the second of each, up to
    REVIEW_SAMPLE: the sample spreads over the feature set's sources."""
    clause_ids = set(store.feature_sets[feature_set_id].clause_ids)
    per_source = [[t for t in store.test_cases.values() if t.source_id == s.id]
                  for s in [*store.requirements.values(), *store.objects.values()] if s.clause_id in clause_ids]
    rounds = (row[n] for n in range(max(map(len, per_source), default=0)) for row in per_source if n < len(row))
    return list(rounds)[:REVIEW_SAMPLE]


def _quotes(quote: str, sentence: str) -> bool:
    """The quote contains the sentence, or is a fragment of it long enough not to be a stray word."""
    q, s = " ".join(quote.split()), " ".join(sentence.split())
    return find_quote(q, s) or (find_quote(s, q) and len(q) >= min(20, len(s) / 2) and q != "")


def open_details(store: Store, clauses: dict[str, Clause], phase: Literal["plan", "analyse", "design", "review"],
                 unit: str) -> list[tuple[str, str | None, str]]:
    """What is still open, as (kind, target, text). kind and target: ("clause", clause id), ("sentence", the
    sentence), ("source", source id), ("item", coverage item id), ("case", test case id)."""
    out: list[tuple[str, str | None, str]] = []
    if phase == "plan":  # 29119-2 TP5: every normative clause is planned or excluded
        for c in clauses.values():
            if not c.sentences or not c.normative or c.id in store.excluded:
                continue
            n = sum(c.id in f.clause_ids for f in store.feature_sets.values())
            if n == 0:
                out.append(("clause", c.id,
                            f"Clause '{c.id}' is unassigned: put it in a feature set or exclude it with a reason."))
            elif n > 1:
                out.append(("clause", c.id,
                            f"Clause '{c.id}' is assigned to several feature sets: keep it in exactly one."))
    elif phase == "analyse":  # 29119-2 TD2: every sentence is analysed, every source is conditioned
        sources = [s for s in [*store.requirements.values(), *store.objects.values()] if s.clause_id == unit]
        gaps = [g for g in store.gaps if g.clause_id == unit]
        for sentence in clauses[unit].sentences:
            if not any(_quotes(s.source_quote, sentence) for s in sources) \
                    and not any(find_quote(g.reason, sentence) for g in gaps):
                out.append(("sentence", sentence,
                            f"Sentence not accounted for in clause '{unit}': \"{sentence}\" -- record a requirement "
                            "or object quoting it, or a gap whose reason quotes it."))
        # an object of which the text states only the presence may rest on its ICS-derived items alone
        # (X.291 10.4 a); one with a stated type, value domain or size may not, nor may a requirement
        for s in sources:
            if not any(c.source_id == s.id for c in store.conditions.values()) \
                    and not any(g.target == s.id for g in gaps) \
                    and not (isinstance(s, TestObject) and not (s.type or s.value_domain or s.size) and any(
                        i.source_id == s.id and i.test_condition_id is None for i in store.coverage_items.values())):
                out.append(("source", s.id,
                            f"Source {s.id} has no test condition: record one or a gap targeting {s.id}."))
    elif phase == "design":  # 29119-2 TD3/TD4: every feasible item has a case or a gap
        for i in batch_items(store, unit):
            if i.feasible \
                    and not any(t.coverage_item_id == i.id and t.review != "rejected" for t in store.test_cases.values()) \
                    and not any(g.target == i.id for g in store.gaps):
                out.append(("item", i.id, f"Coverage item {i.id} has no test case: write one, mark it infeasible, "
                                          f"or record a gap targeting {i.id}."))
    else:  # review: every sampled case is judged
        for t in review_sample(store, unit):
            if t.review == "pending":
                out.append(("case", t.id, f"Test case {t.id} is still pending: accept it or reject it with a defect."))
    return out


def open_items(store: Store, clauses: dict[str, Clause], phase: Literal["plan", "analyse", "design", "review"],
               unit: str) -> list[str]:
    return [text for _, _, text in open_details(store, clauses, phase, unit)]


def traceability_errors(store: Store) -> list[str]:  # X.291 10.4: closed traceability
    out: list[str] = []
    sources = store.requirements.keys() | store.objects.keys()
    for r in [*store.conditions.values(), *store.coverage_items.values(), *store.ics.values()]:
        if r.source_id not in sources:
            out.append(f"{r.id} has source_id {r.source_id}, which is not a requirement or object.")
    for i in store.coverage_items.values():
        if i.test_condition_id and i.test_condition_id not in store.conditions:
            out.append(f"{i.id} has unknown test_condition_id {i.test_condition_id}.")
        if i.ics_item_id and i.ics_item_id not in store.ics:
            out.append(f"{i.id} has unknown ics_item_id {i.ics_item_id}.")
        n = sum(t.coverage_item_id == i.id and t.review != "rejected" for t in store.test_cases.values())
        if i.feasible and n > 1:
            out.append(f"Feasible coverage item {i.id} has {n} non-rejected test cases.")
    for t in store.test_cases.values():
        if t.coverage_item_id not in store.coverage_items:
            out.append(f"{t.id} has unknown coverage_item_id {t.coverage_item_id}.")
    for i in store.ics.values():
        if i.depends_on and i.depends_on not in store.ics:
            out.append(f"{i.id} depends_on unknown {i.depends_on}.")
    return out
