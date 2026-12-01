"""ICS rules. Statuses follow ISO/IEC 9646-7; what the ICS drives follows X.291 10.4 a)."""
from planharness.models import Clause, ICSItem, Requirement, TestObject
from planharness.store import Store
from planharness.techniques import Draft

_OPTION_GRANTING = ("may", "should", "should_not")


def derive_item(source: Requirement | TestObject, clause: Clause, new_id: str) -> ICSItem | None:
    """An item exists only where the standard leaves a choice (9646-7: o, c); informative clauses give none.
    Status o.n and kind value are set later by tools."""
    if not clause.normative:
        return None
    if isinstance(source, TestObject):
        if source.presence not in ("optional", "conditional"):
            return None
        verb = "supported" if source.kind == "behaviour" else "present"
        feature = f"{source.name} is {verb}"
        status = "c" if source.presence == "conditional" else "o"
        condition = source.condition if status == "c" else None
    else:
        if source.modality not in _OPTION_GRANTING:
            return None
        feature, status, condition = source.text, "o", None
    return ICSItem(id=new_id, source_id=source.id, role=source.role, feature=feature, kind="support",
                   status=status, group=None, condition=condition, depends_on=None)


def ics_drafts(source: Requirement | TestObject, item: ICSItem | None) -> list[Draft]:
    """Coverage items the ICS drives (X.291 10.4 a): capability per item, absence for an object declared
    unsupported, presence for a mandatory object."""
    if isinstance(source, TestObject):
        name = source.name
        if item is None:
            if source.presence == "mandatory":
                return [("presence", "nominal", "valid_behaviour", f"Verify that {name} is present.")]
            return []
        return [("capability", "nominal", "capability", f"Verify that {name} is present."),
                ("absence", "negative", "invalid_behaviour",
                 f"Verify the behaviour of the implementation when {name} is absent.")]
    if item is None:
        return []
    return [("capability", "nominal", "capability",
             f"Verify that the implementation supports: {source.text.rstrip('.')}.")]


def selection(source_id: str, store: Store) -> list[str]:
    """The ICS item of the source (kind support) and the items it depends on, nearest first."""
    item = next((i for i in store.ics.values() if i.source_id == source_id and i.kind == "support"), None)
    ids: list[str] = []
    while item is not None and item.id not in ids:
        ids.append(item.id)
        item = store.ics.get(item.depends_on) if item.depends_on else None
    return ids
