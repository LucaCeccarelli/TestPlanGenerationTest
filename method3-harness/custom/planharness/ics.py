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
    """Coverage items that need no test condition. From the ICS (X.291 10.4 a): capability per item, absence for an
    object declared unsupported, presence for a mandatory object. From the object itself: one conformity item per
    attribute the standard states (type, value domain, size), so that no stated property is left without an item
    whichever technique the analyst then picks."""
    if isinstance(source, Requirement):
        return [] if item is None else [("capability", "nominal", "capability",
                                          f"Verify that the implementation supports: {source.text.rstrip('.')}.")]
    name, received = source.name, source.direction == "received"
    out: list[Draft] = []
    if item is not None:
        # an optional element left out is conforming behaviour, not an error
        without = f"Verify that the implementation accepts input without {name}." if received else \
            f"Verify that what the implementation produces is valid without {name}, when the supplier declares it not supported."
        out += [("capability", "nominal", "capability", f"Verify that {name} is present."),
                ("absence", "nominal", "valid_behaviour", without)]
    elif source.presence == "mandatory":
        out.append(("presence", "nominal", "valid_behaviour", f"Verify that {name} is present."))
    subject = f"the implementation accepts {name}" if received else f"{name}, as produced by the implementation,"
    for value, check, kind, text in ((source.type, "encoding_valid", "nominal", "encoded as"),
                                     (source.value_domain, "value_valid", "nominal", "with a value in" if received else "has a value in"),
                                     (source.size, "boundary", "boundary", "of a size within" if received else "has a size within")):
        if value and value.strip():
            verb = text if received or check != "encoding_valid" else "is encoded as"
            out.append((check, kind, "valid_behaviour", f"Verify that {subject} {verb}: {value.strip()}."))
    return out


def selection(source_id: str, store: Store) -> list[str]:
    """The ICS item of the source (kind support) and the items it depends on, nearest first."""
    item = next((i for i in store.ics.values() if i.source_id == source_id and i.kind == "support"), None)
    ids: list[str] = []
    while item is not None and item.id not in ids:
        ids.append(item.id)
        item = store.ics.get(item.depends_on) if item.depends_on else None
    return ids
