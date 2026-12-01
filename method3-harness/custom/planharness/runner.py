"""The loop: phases in order, units per phase, fresh sessions per unit, leftovers turned into gaps (spec: "The
loop", "Phases and agents")."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .gates import BATCH, REVIEW_SAMPLE, open_details, review_sample  # noqa: F401  (REVIEW_SAMPLE re-exported)
from .ingest import ingest
from .models import Clause, Gap
from .prompts import packet, system_prompt
from .providers import Event, Provider, ProviderError
from .store import Store, utc_now
from .tools import tools_for

MAX_TURNS = 30  # turns per session
MAX_SESSIONS = 3  # sessions per unit; a session that stopped on a provider error is not counted
WAITS = (30, 60, 120, 240, 480)  # seconds before each retry of a session that failed on a provider error
SLEEP = time.sleep  # replaced by the tests
TRACE_CUT = 2000  # characters kept of a reply or a tool result in trace/events.jsonl
_READ_ONLY = {"read_clause", "search_standard", "finish_unit"}  # calls that record nothing: not progress
PHASES = (("plan", "planner"), ("analyse", "analyst"), ("design", "designer"), ("review", "reviewer"))
_UNASSIGNED = "clause not assigned to a feature set"


def select(clauses: list[Clause], ids: list[str] | None) -> dict[str, Clause]:
    """The clauses a run works on: all, or each listed id with its sub-clauses ("8.2" selects 8.2 and 8.2.1)."""
    return {c.id: c for c in clauses if ids is None or any(c.id == i or c.id.startswith(i + ".") for i in ids)}


class _Run:
    def __init__(self, store: Store, document: dict[str, Clause], clauses: dict[str, Clause], provider: Provider,
                 reviewer: Provider, log: Callable[[str], None], trace: Path, parallel: int = 1):
        """`document` is every clause (what the tools can read); `clauses` the selection the units come from.
        `parallel` is the number of analyse or design units worked on at the same time."""
        self.store, self.document, self.clauses = store, document, clauses
        self.provider, self.reviewer, self.log, self.trace = provider, reviewer, log, trace
        self.parallel = parallel

    def on_event(self, phase: str, unit: str, e: Event) -> None:
        data = e.data if e.kind == "tool_call" else str(e.data)[:TRACE_CUT]
        with self.store.lock, open(self.trace, "a") as f:
            f.write(json.dumps({"ts": utc_now(), "phase": phase, "unit": unit, "kind": e.kind, "name": e.name,
                                "data": data}, default=str) + "\n")
        if e.kind == "tool_result":
            first = str(e.data).splitlines()[0] if str(e.data) else ""
            where = f"[{unit}] " if self.parallel > 1 else ""  # lines of several units interleave
            self.log(f"    {where}{e.name}: {first[:100]}")

    def session(self, phase: str, agent: str, unit: str) -> bool:
        """One fresh session; True when it recorded something (an accepted call that writes). A provider error is
        journalled as a session with stop "error" and the same session is retried after each of WAITS."""
        store = self.store
        start = len(store.events)
        for wait in (*WAITS, None):
            started = utc_now()
            with store.lock:  # another unit may be writing
                text = packet(agent, store, self.clauses, unit)
            try:
                r = (self.reviewer if agent == "reviewer" else self.provider).run_session(
                    system_prompt(agent), text,
                    tools_for(agent, store, self.document, unit, self.clauses), MAX_TURNS,
                    lambda e: self.on_event(phase, unit, e))
                break
            except ProviderError as e:
                store.event("session", phase=phase, unit=unit, stop="error", turns=0, input_tokens=0,
                            output_tokens=0, model_seconds=0.0, started=started, error=str(e))
                if wait is None:
                    raise
                self.log(f"{phase} {unit}: provider error ({e}); retrying in {wait} s")
                store.event("wait", phase=phase, unit=unit, seconds=wait)
                SLEEP(wait)
        progress = any(e["kind"] == "tool" and e["accepted"] and e["name"] not in _READ_ONLY
                       and (e.get("agent"), e.get("unit")) == (agent, unit)  # not a call of a parallel unit
                       for e in store.events[start:])
        store.event("session", phase=phase, unit=unit, stop=r.stop, turns=r.turns, input_tokens=r.input_tokens,
                    output_tokens=r.output_tokens, model_seconds=r.model_seconds, started=started)
        return progress

    def count(self, phase: str, unit: str) -> int:
        return sum(e["kind"] == "session" and e["phase"] == phase and e["unit"] == unit and e["stop"] != "error"
                   for e in self.store.events)

    def sessions(self, phase: str, agent: str, unit: str) -> None:
        """Up to MAX_SESSIONS sessions, counting those of an earlier run; a further one only after progress."""
        for _ in range(MAX_SESSIONS - self.count(phase, unit)):
            with self.store.lock:
                still_open = open_details(self.store, self.clauses, phase, unit)
            if not still_open or not self.session(phase, agent, unit):
                return

    def close(self, phase: str, unit: str) -> None:
        """What is still open becomes gaps the gate recognises (29119-2 TD2-TD4; X.291 10.3.6)."""
        store = self.store
        within = f"within {self.count(phase, unit)} session(s)"
        with store.lock:
            self._close(phase, unit, within)

    def _close(self, phase: str, unit: str, within: str) -> None:
        store = self.store
        for kind, target, text in open_details(store, self.clauses, phase, unit):
            if kind == "clause":  # 29119-2 TP5: the clause leaves the plan, with the reason
                reason = _UNASSIGNED
                if not any(g.clause_id == target and g.reason == reason for g in store.gaps):  # a rerun after a crash
                    store.add(Gap(target=None, clause_id=target, stage="extract", reason=reason))
                store.event("exclude", clause_id=target, reason=reason)
            elif kind == "sentence":
                store.add(Gap(target=None, clause_id=unit, stage="extract",
                              reason=f"Sentence not analysed {within}: \"{target}\""))
            elif kind == "source":
                store.add(Gap(target=target, clause_id=unit, stage="model",
                              reason=f"No test condition recorded {within}."))
            elif kind == "item":
                store.add(Gap(target=target, clause_id=store.coverage_items[target].clause_id, stage="generate",
                              reason=f"No test case written {within}."))
            # kind "case": a case left unjudged stays pending

    def units(self, phase: str) -> list[str]:
        store = self.store
        if phase == "plan":
            return ["outline"]
        if phase == "analyse":
            return [c.id for c in self.clauses.values() if c.normative and c.sentences and c.id not in store.excluded
                    and any(c.id in f.clause_ids for f in store.feature_sets.values())]
        if phase == "design":
            per_source: dict[str, int] = {}
            for i in store.coverage_items.values():
                per_source[i.source_id] = per_source.get(i.source_id, 0) + 1
            return [f"{s}#{n}" for s, k in per_source.items() for n in range(1, (k - 1) // BATCH + 2)]
        return list(store.feature_sets)

    def review(self, fs: str) -> None:
        """P4: the sample is judged; a rejected case goes back to the designer once, then to one more review.
        A sampled case left rejected becomes a gap. A `review_round` event marks each finished round, so a rerun
        resumes where the run stopped."""
        store = self.store
        rounds = {e["round"] for e in store.events if e["kind"] == "review_round" and e["unit"] == fs}
        if 1 not in rounds:
            self.sessions("review", "reviewer", fs)
            store.event("review_round", unit=fs, round=1)
        if 2 not in rounds:
            gapped = {g.target for g in store.gaps}
            rewrite = [t for t in review_sample(store, fs)
                       if t.review == "rejected" and t.rejections == 1 and t.coverage_item_id not in gapped]
            for unit in dict.fromkeys(self.design_unit(t.coverage_item_id) for t in rewrite):
                self.session("design", "designer", unit)
            if any(t.review == "pending" and t.rejections for t in review_sample(store, fs)):  # a rewrite to judge
                self.session("review", "reviewer", fs)
            store.event("review_round", unit=fs, round=2)
        for t in review_sample(store, fs):
            item = t.coverage_item_id
            if t.review == "rejected" \
                    and not any(c.coverage_item_id == item and c.review != "rejected" for c in store.test_cases.values()) \
                    and not any(g.target == item for g in store.gaps):
                store.add(Gap(target=item, clause_id=store.coverage_items[item].clause_id, stage="generate",
                              reason=f"rejected{' twice' if t.rejections >= 2 else ''}: {t.defect}"))

    def design_unit(self, item_id: str) -> str:
        item = self.store.coverage_items[item_id]
        ids = [i.id for i in self.store.coverage_items.values() if i.source_id == item.source_id]
        return f"{item.source_id}#{ids.index(item_id) // BATCH + 1}"

    def unit(self, phase: str, agent: str, unit: str) -> None:
        self.log(f"{phase} {unit}: start")
        if phase == "review":
            self.review(unit)
        else:
            self.sessions(phase, agent, unit)
            self.close(phase, unit)
        self.store.event("unit_done", phase=phase, unit=unit)
        self.log(f"{phase} {unit}: done")

    def phases(self) -> None:
        store = self.store
        for phase, agent in PHASES:
            if store.done(phase):
                continue
            todo = [u for u in self.units(phase) if not store.done(phase, u)]
            if self.parallel > 1 and phase in ("analyse", "design"):  # units of these phases are independent
                pool = ThreadPoolExecutor(self.parallel)
                try:
                    for f in [pool.submit(self.unit, phase, agent, u) for u in todo]:
                        f.result()  # the first failure ends the run; finished units stay in the journal
                finally:
                    pool.shutdown(wait=True, cancel_futures=True)
            else:
                for u in todo:
                    self.unit(phase, agent, u)
            store.event("phase_done", phase=phase)
            if phase == "plan":
                planned = {c for f in store.feature_sets.values() for c in f.clause_ids}
                by_harness = sum(r == _UNASSIGNED for r in store.excluded.values())
                self.log(f"plan: {len(planned)} clauses planned in {len(store.feature_sets)} feature sets; "
                         f"{len(store.excluded) - by_harness} excluded by the planner, {by_harness} excluded by the "
                         "harness (not assigned)")


def run(pdf: str, out_dir: str, provider: Provider, clause_ids: list[str] | None = None,
        reviewer: Provider | None = None, log: Callable[[str], None] = print, parallel: int = 1) -> Store:
    journal = Path(out_dir) / "work" / "journal.jsonl"
    trace = Path(out_dir) / "trace" / "events.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    trace.parent.mkdir(parents=True, exist_ok=True)
    resumed = journal.exists() and journal.stat().st_size > 0
    store = Store.open(str(journal))
    if resumed:
        store.event("restart")
    document = ingest(pdf)
    _Run(store, {c.id: c for c in document}, select(document, clause_ids), provider, reviewer or provider, log,
         trace, parallel).phases()
    return store
