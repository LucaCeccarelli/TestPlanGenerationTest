"""PDF -> clauses (headings kept by font signal and accepted in reading order) and normative sentences."""
import re
from collections import Counter
from typing import NamedTuple

import pymupdf

from planharness.models import Clause

_NUM = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,6}|[A-Z](?:\.\d{1,2})+)\s+([A-Za-z].*)$")
_ANNEX = re.compile(r"^Annex ([A-Z])\b\s*(.*)$")
_LEADER = re.compile(r"\.{3,}\s*\d+$")  # table of contents entry
_PAREN = re.compile(r"\((?:informative|normative)\)", re.I)
_MODAL = re.compile(r"\b(?:shall|should|may)\b")  # also matches "shall not" / "should not"


class Line(NamedTuple):
    text: str
    bbox: tuple
    size: float = 0.0
    bold: bool = False
    row: bool = False  # a table row, never a heading


def _ws(s: str) -> str:
    return " ".join(s.split())  # str.split() treats tab and \xa0 as whitespace


_NUMBER_ONLY = re.compile(r"^(?:\d{1,2}|[A-Z])(?:\.\d{1,2}){1,6}$|^\d{1,2}$")


def _join_baselines(lines: list[Line]) -> list[Line]:
    """A number-only line followed by a line to its right on the same baseline is one heading line."""
    out: list[Line] = []
    for l in lines:
        a = out[-1] if out else None
        if a and not a.row and not l.row and _NUMBER_ONLY.match(a.text) and l.bbox[0] >= a.bbox[2] - 1:
            overlap = min(a.bbox[3], l.bbox[3]) - max(a.bbox[1], l.bbox[1])
            if overlap > (a.bbox[3] - a.bbox[1]) / 2:
                out[-1] = a._replace(text=a.text + " " + l.text,
                                     bbox=(a.bbox[0], min(a.bbox[1], l.bbox[1]), l.bbox[2], max(a.bbox[3], l.bbox[3])))
                continue
        out.append(l)
    return out


def normative_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.;])\s+", _ws(text)) if _MODAL.search(s)]


def find_quote(text: str, quote: str) -> bool:
    return _ws(quote) in _ws(text)


def _place_tables(lines: list[Line], tables) -> list[Line]:
    """Replace the lines inside each table box by one `cell | cell` line per row, at the table's position."""
    for t in tables:
        x0, y0, x1, y1 = t.bbox
        lines = [l for l in lines if not (l.bbox[0] >= x0 - 2 and l.bbox[1] >= y0 - 2
                                          and l.bbox[2] <= x1 + 2 and l.bbox[3] <= y1 + 2)]
        rows = [Line(" | ".join(c for c in (_ws(c or "") for c in r) if c), t.bbox, row=True) for r in t.extract()]
        i = next((k for k, l in enumerate(lines) if l.bbox[1] >= y0), len(lines))
        lines[i:i] = rows
    return lines


def _read(pdf_path: str) -> tuple[list[Line], float]:
    lines, sizes = [], Counter()
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            page_lines = []
            for b in page.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    sp = l["spans"]
                    text = _ws("".join(s["text"] for s in sp))  # _ws also folds tabs and nbsp
                    if not text:
                        continue
                    for s in sp:
                        sizes[round(s["size"], 1)] += len(s["text"])
                    bold = any(s["flags"] & 16 or "bold" in s["font"].lower() for s in sp)
                    page_lines.append(Line(text, tuple(l["bbox"]), max(s["size"] for s in sp), bold))
            # find_tables prints a notice on pages without tables, so only look where there are drawings
            if page.get_drawings():
                page_lines = _place_tables(page_lines, page.find_tables().tables)
            lines += _join_baselines(page_lines)
    return lines, (sizes.most_common(1)[0][0] if sizes else 0.0)


def _candidate(line: Line):
    if line.row or _LEADER.search(line.text):
        return None
    if m := _ANNEX.match(line.text):
        return m[1], m[2], True
    if m := _NUM.match(line.text):
        return m[1], m[2], False
    return None


def _small(parts: list[str]) -> bool:
    return all(p in ("1", "2") for p in parts)


def _accepts(prev: str, cand: str, annex: bool) -> bool:
    """cand is a descendant of prev, or the next sibling (tolerating one skipped) of prev or an ancestor."""
    p, c = prev.split("."), cand.split(".")
    if len(c) > len(p) and c[:len(p)] == p:
        return _small(c[len(p):])
    k = next((i for i in range(min(len(p), len(c))) if p[i] != c[i]), None)
    if k is None or not _small(c[k + 1:]):
        return False
    if k == 0 and c[0].isalpha():  # annex letters are only reached through an `Annex X` line
        return annex and (c[0] == "A" if p[0].isdigit() else ord(c[0]) == ord(p[0]) + 1)
    if k == 0:
        return p[0].isdigit() and int(c[0]) == int(p[0]) + 1
    return 1 <= int(c[k]) - int(p[k]) <= 2


def ingest(pdf_path: str) -> list[Clause]:
    lines, body = _read(pdf_path)
    cands = {i: c for i, l in enumerate(lines) if (c := _candidate(l))}
    big = lambda l: l.bold or l.size > body + 0.1  # noqa: E731
    signal = any(big(lines[i]) for i in cands)  # the font signal
    if signal:
        cands = {i: c for i, c in cands.items() if big(lines[i])}
    heads: list[list] = []  # id, title, body lines
    front: list[str] = []  # text before the first heading
    informative: set[str] = set()  # top-level letters of informative annexes
    skip: set[int] = set()
    for i, line in enumerate(lines):
        if i in skip:
            continue
        c = cands.get(i)
        if c and len(heads) >= 3 and c[0] == heads[0][0] and _ws(c[1]).lower() == _ws(heads[0][1]).lower():
            heads, informative = [], set()  # what came so far was a table of contents
        if c and (_accepts(heads[-1][0], c[0], c[2]) if heads else c[0] in ("0", "1")):  # the root is the first top-level clause
            cid, title, annex = c
            if annex:
                ahead = [j for j in range(i + 1, len(lines)) if lines[j].text and not lines[j].row][:2]
                if "(informative)" in lines[i].text or any("(informative)" in lines[j].text for j in ahead):
                    informative.add(cid)
                title = _ws(_PAREN.sub("", title))
                for j in ahead:
                    t = lines[j].text
                    if _PAREN.fullmatch(t):
                        skip.add(j)
                    elif not title and j not in cands and (big(lines[j]) if signal else len(t) <= 80 and not t.endswith(".")):
                        title = t
                        skip.add(j)
            heads.append([cid, title, []])
        else:
            (heads[-1][2] if heads else front).append(line.text)
    out = []
    if not heads:
        heads.append(["0", "", front])
    elif front:
        out.append(Clause(id="0", title="", text="\n".join(front).strip(), normative=False,
                          sentences=normative_sentences(" ".join(front))))
    for cid, title, body_lines in heads:
        text = "\n".join(body_lines).strip()
        out.append(Clause(id=cid, title=title, text=text, normative=cid.split(".")[0] not in informative,
                          sentences=normative_sentences(text)))
    return out
