import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from . import models
from .models import Requirement, TestObject

# record class name -> (attribute, id prefix)
_DICTS = {
    "FeatureSet": "feature_sets", "Requirement": "requirements", "TestObject": "objects", "ICSItem": "ics",
    "TestCondition": "conditions", "CoverageItem": "coverage_items", "TestCase": "test_cases",
}
_PREFIX = {"R": "requirements", "O": "objects", "FS": "feature_sets", "ICS": "ics", "TCOND": "conditions",
           "CI": "coverage_items", "TC": "test_cases"}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    """Append-only JSONL journal; the state is rebuilt by replaying it."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.RLock()  # held for each tool call and each append when units run in parallel
        self.feature_sets, self.requirements, self.objects, self.ics = {}, {}, {}, {}
        self.conditions, self.coverage_items, self.test_cases = {}, {}, {}
        self.gaps: list[models.Gap] = []
        self.events: list[dict] = []
        self.roles: dict[str, str] = {}
        self.excluded: dict[str, str] = {}
        self.first_ts: str | None = None  # wall time of the first and last entries (older journals have none)
        self.last_ts: str | None = None
        self.restarts: list[tuple[str | None, str | None]] = []  # (last entry before the restart, the restart)

    @classmethod
    def open(cls, path: str) -> "Store":
        store = cls(path)
        p = Path(path)
        if not p.exists():
            p.touch()
        lines = [x for x in p.read_text().splitlines() if x.strip()]
        for n, line in enumerate(lines):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                if n == len(lines) - 1:  # a write cut short by a crash: drop it from the file too
                    p.write_text("".join(x + "\n" for x in lines[:n]))
                    break
                raise
            store._apply(entry)
        data = p.read_bytes()
        if data and not data.endswith(b"\n"):  # so that the next append does not glue onto the last line
            with open(path, "a") as f:
                f.write("\n")
        return store

    def _append(self, entry: dict) -> None:
        with self.lock:
            entry["ts"] = utc_now()
            with open(self.path, "a") as f:
                f.write(json.dumps(entry) + "\n")
            self._apply(entry)

    def _apply(self, entry: dict) -> None:
        ts = entry.get("ts")
        if entry["type"] == "event" and entry["kind"] == "restart":
            self.restarts.append((self.last_ts, ts))
        if ts:
            self.first_ts, self.last_ts = self.first_ts or ts, ts
        if entry["type"] == "event":
            self.events.append(entry)
            if entry["kind"] == "role":
                self.roles[entry["name"]] = entry["description"]
            elif entry["kind"] == "exclude":
                self.excluded[entry["clause_id"]] = entry["reason"]
            return
        record = getattr(models, entry["type"]).model_validate(entry["data"])
        if entry["type"] == "Gap":
            self.gaps.append(record)
        else:
            getattr(self, _DICTS[entry["type"]])[record.id] = record

    def add(self, record: BaseModel) -> None:
        self._append({"type": type(record).__name__, "data": record.model_dump()})

    def event(self, kind: str, **data) -> None:
        if {"type", "kind", "ts"} & data.keys():
            raise ValueError("event data cannot use the reserved keys 'type', 'kind' and 'ts'")
        self._append({"type": "event", "kind": kind, **data})

    def next_id(self, prefix: str) -> str:
        return f"{prefix}-{len(getattr(self, _PREFIX[prefix])) + 1:04d}"

    def source(self, id: str) -> Requirement | TestObject:
        return self.requirements[id] if id in self.requirements else self.objects[id]

    def done(self, phase: str, unit: str | None = None) -> bool:
        return any(
            e["phase"] == phase
            and (e["kind"] == "phase_done" or (unit is not None and e["kind"] == "unit_done" and e["unit"] == unit))
            for e in self.events if e["kind"] in ("phase_done", "unit_done")
        )
