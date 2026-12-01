import pymupdf
import pytest


def make_pdf(path, lines):
    """One line of text each; a line starting with '#' is a bold heading (the '#' is dropped)."""
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        bold = line.startswith("#")
        page.insert_text((50, 60 + 14 * i), line.lstrip("#"), fontsize=10, fontname="hebo" if bold else "helv")
    doc.save(path)
    return str(path)


SAMPLE = [
    "#1 Scope",
    "This part describes an invented protocol.",
    "#2 Messages",
    "#2.1 Request",
    "The reader shall send a request. The request may carry a nonce of 8 to 64 bytes.",
    "#2.2 Response",
    "The device shall answer within 5 seconds. Field status is mandatory. Field detail is optional.",
    "#Annex A (informative)",
    "#A.1 Examples",
    "An implementation should log errors.",
]


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """The runner's retry waits, recorded instead of slept."""
    from planharness import runner
    slept = []
    monkeypatch.setattr(runner, "SLEEP", slept.append)
    return slept


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory):
    return make_pdf(tmp_path_factory.mktemp("pdf") / "sample.pdf", SAMPLE)


@pytest.fixture(scope="session")
def plain_pdf(tmp_path_factory):
    """The same document without any bold heading."""
    return make_pdf(tmp_path_factory.mktemp("pdf") / "plain.pdf", [l.lstrip("#") for l in SAMPLE])
