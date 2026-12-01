from conftest import make_pdf
from planharness.ingest import find_quote, ingest, normative_sentences


def test_clauses_in_order(sample_pdf):
    assert [c.id for c in ingest(sample_pdf)] == ["1", "2", "2.1", "2.2", "A", "A.1"]


def test_checklist_and_informative_flag(sample_pdf):
    c = {c.id: c for c in ingest(sample_pdf)}
    assert len(c["2.1"].sentences) == 2 and c["1"].sentences == []
    assert c["2.1"].normative and not c["A.1"].normative and not c["A"].normative
    assert c["2.1"].title == "Request" and "shall send" in c["2.1"].text
    assert "Request" not in c["2.1"].text


def test_no_heading_gives_one_clause(tmp_path):
    pdf = make_pdf(tmp_path / "p.pdf", ["Plain text. The unit shall work.", "Some bytes follow here."])
    (c,) = ingest(pdf)
    assert c.id == "0" and c.title == "" and c.normative and len(c.sentences) == 1


def test_out_of_order_numbers_are_not_headings(tmp_path):
    pdf = make_pdf(tmp_path / "p.pdf", ["1 Scope", "5 items are listed.", "1.3 Odd row", "2 Next"])
    assert [c.id for c in ingest(pdf)] == ["1", "2"]


def test_modals_listed_once():
    s = normative_sentences("It shall not fail. It should not; it may. Nothing here. A shall and may.")
    assert s == ["It shall not fail.", "It should not;", "it may.", "A shall and may."]


def test_plain_document_uses_order_only(plain_pdf):
    assert [c.id for c in ingest(plain_pdf)] == ["1", "2", "2.1", "2.2", "A", "A.1"]


def ids(tmp_path, lines):
    return [c.id for c in ingest(make_pdf(tmp_path / "p.pdf", lines))]


def test_article_a_is_not_annex_a(tmp_path):
    assert ids(tmp_path, ["#1 Scope", "#2 Messages", "A request shall be sent.", "#3 End"]) == ["1", "2", "3"]
    assert ids(tmp_path, ["1 Scope", "2 Messages", "A request shall be sent.", "3 End"]) == ["1", "2", "3"]


def test_oid_lines_are_not_headings(tmp_path):
    lines = ["#1 Scope", "1.0.18013.5.1 name", "#2 Messages", "2.5.29.15 keyUsage", "#2.1 Request"]
    assert ids(tmp_path, lines) == ["1", "2", "2.1"]
    assert ids(tmp_path, [l.lstrip("#") for l in lines]) == ["1", "2", "2.1"]


def test_non_bold_table_rows_are_not_headings(tmp_path):
    lines = ["#1 Scope", "#2 Messages", "#2.1 Request", "3 Data Request Denied", "10 OK", "#2.2 Response"]
    assert ids(tmp_path, lines) == ["1", "2", "2.1", "2.2"]


def test_missing_headings_do_not_stall(tmp_path):
    assert ids(tmp_path, ["#1 A", "#2 B", "#2.1 C", "#2.3 D", "#3 E"]) == ["1", "2", "2.1", "2.3", "3"]  # skipped sibling
    assert ids(tmp_path, ["#1 A", "#2 B", "#4 C", "#3 D"]) == ["1", "2", "3"]  # only +1 at top level
    assert ids(tmp_path, ["#1 A", "#1.1 B", "#1.3.1 C", "#1.4 D"]) == ["1", "1.1", "1.3.1", "1.4"]  # skipped parent


def test_table_of_contents_is_discarded(tmp_path):
    lines = ["Contents", "1 Scope ........ 3", "2 Messages ........ 4", "2.1 Request ........ 4",
             "1 Scope", "Body one.", "2 Messages", "2.1 Request", "The reader shall ask."]
    cl = ingest(make_pdf(tmp_path / "p.pdf", lines))
    assert [c.id for c in cl] == ["0", "1", "2", "2.1"] and cl[0].text.startswith("Contents")  # the contents stay in front matter
    cl = cl[1:]
    assert cl[0].text == "Body one." and len(cl[2].sentences) == 1
    cl = ingest(make_pdf(tmp_path / "q.pdf", ["Contents", "1 Scope", "2 Messages", "2.1 Request",
                                              "#1 Scope", "Body one.", "#2 Messages"]))
    assert [c.id for c in cl] == ["0", "1", "2"] and cl[1].text == "Body one."


def test_body_line_with_first_number_does_not_restart(tmp_path):
    lines = ["#1 Scope", "#2 Messages", "#2.1 Request", "#2.2 Response", "#1 Step one of the exchange", "#3 End"]
    assert ids(tmp_path, lines) == ["1", "2", "2.1", "2.2", "3"]
    plain = ["1 Scope", "2 Messages", "2.1 Request", "2.2 Response", "1 first list item", "3 End"]
    assert ids(tmp_path, plain) == ["1", "2", "2.1", "2.2", "3"]


def test_front_matter_line_is_not_the_root(tmp_path):
    cl = ingest(make_pdf(tmp_path / "p.pdf", ["#3 Foreword item", "Some preface.", "#1 Scope", "#2 Next"]))
    assert [c.id for c in cl] == ["0", "1", "2"]


def test_front_matter_is_clause_zero(tmp_path):
    cl = ingest(make_pdf(tmp_path / "p.pdf", ["Preface text. It shall be read.", "#1 Scope", "Body."]))
    assert [c.id for c in cl] == ["0", "1"]
    assert not cl[0].normative and cl[0].title == "" and cl[0].text == "Preface text. It shall be read."


def test_annex_without_title_keeps_body_line(tmp_path):
    for bold in ("#", ""):
        cl = {c.id: c for c in ingest(make_pdf(tmp_path / "p.pdf", [
            f"{bold}1 Scope", f"{bold}Annex A", "(informative)", "This annex gives examples that are long enough to be a sentence."]))}
        assert cl["A"].title == "" and "gives examples" in cl["A"].text and not cl["A"].normative


def test_annex_on_three_lines(tmp_path):
    lines = ["#1 Scope", "#Annex A", "(informative)", "#Examples", "#A.1 Case", "An item should exist."]
    cl = {c.id: c for c in ingest(make_pdf(tmp_path / "p.pdf", lines))}
    assert list(cl) == ["1", "A", "A.1"] and cl["A"].title == "Examples"
    assert cl["1"].normative and not cl["A"].normative and not cl["A.1"].normative


def test_drawn_table_stays_in_its_clause_once(tmp_path):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for y, t, f in [(60, "1 Scope", "hebo"), (74, "2 Messages", "hebo"), (88, "The fields follow.", "helv"),
                    (240, "3 End", "hebo")]:
        page.insert_text((50, y), t, fontsize=10, fontname=f)
    for r, row in enumerate([("Field", "Meaning"), ("status", "mandatory")]):
        for k, cell in enumerate(row):
            rect = pymupdf.Rect(50 + 120 * k, 100 + 30 * r, 170 + 120 * k, 130 + 30 * r)
            page.draw_rect(rect)
            page.insert_text((rect.x0 + 5, rect.y0 + 18), cell, fontsize=10)
    doc.save(tmp_path / "t.pdf")
    cl = {c.id: c for c in ingest(str(tmp_path / "t.pdf"))}
    assert list(cl) == ["1", "2", "3"]
    assert "Field | Meaning" in cl["2"].text and cl["2"].text.count("status") == 1
    assert "status" not in cl["3"].text and "status" not in cl["1"].text


def _two_part_pdf(path, items):
    """items: (x, y, text, fontname)"""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for x, y, t, f in items:
        page.insert_text((x, y), t, fontsize=10, fontname=f)
    doc.save(path)
    return str(path)


def test_number_and_title_on_one_baseline(tmp_path):
    pdf = _two_part_pdf(tmp_path / "p.pdf", [
        (50, 60, "1 Top", "hebo"), (72, 80, "1.1.1\t", "hebo"), (110, 80, "Deep title", "hebo"),
        (50, 100, "The unit shall work.", "helv"), (72, 120, "4.2.1.2", "helv"), (50, 140, "1.2 Next", "hebo")])
    cl = {c.id: c for c in ingest(pdf)}
    assert list(cl) == ["1", "1.1.1", "1.2"]
    assert cl["1.1.1"].title == "Deep title" and "4.2.1.2" in cl["1.1.1"].text and len(cl["1.1.1"].sentences) == 1


def test_annex_with_nbsp(tmp_path):
    pdf = _two_part_pdf(tmp_path / "p.pdf", [
        (50, 60, "1 Scope", "hebo"), (50, 80, "Annex\xa0A", "hebo"), (50, 96, "(informative)", "helv"),
        (50, 112, "Examples", "hebo"), (50, 130, "A.1 Case", "hebo")])
    cl = {c.id: c for c in ingest(pdf)}
    assert list(cl) == ["1", "A", "A.1"] and not cl["A"].normative and not cl["A.1"].normative
    assert cl["A"].title == "Examples"


def test_find_quote_ignores_whitespace():
    assert find_quote("The reader  shall\nsend a request.", "reader shall send") and not find_quote("abc", "abd")
