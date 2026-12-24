import io
import zipfile

import pytest
from docx_builder import new_document, track

from specradar import spec
from specradar.spec import (
    make_line,
    paragraph_text,
    parse,
    split_heading,
    version_code,
    version_name,
)


@pytest.fixture
def clauses():
    document = new_document()
    document.add_paragraph("Cover text")
    document.add_paragraph("5\tProcedures", "Heading 1")
    document.add_paragraph("5.1\tDoor timer", "Heading 2")
    document.add_paragraph("The door shall:")
    document.add_paragraph("1>\tif D100 expires:", "B1")
    document.add_paragraph("2>\tclose; or", "B2")
    document.add_paragraph("3>\tring the bell.", "B2")  # the Word style is wrong, "3>" is right
    document.add_paragraph("continued without a marker", "B2")
    document.add_paragraph("NOTE:\tBells are optional.", "NO")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "D100", "Stops on close"
    document.add_paragraph("5.2\tLost style")  # a heading that Word shows as plain text
    document.add_paragraph("5.2.1\tLost child")
    document.add_paragraph("5.1 is not a heading here: no tab")
    document.add_paragraph("  door ::= SEQUENCE {", "PL")
    document.add_paragraph("5.2\tLost style", "Heading 2")  # the same number twice
    document.add_paragraph("–\tDoorMessage", "Heading 3")
    document.add_paragraph("–\tLostMessage")
    return {clause.number: clause for clause in parse(document, "10.0.0")}


def test_nesting_follows_the_printed_marker(clauses):
    rules = [(line.depth, line.text) for line in clauses["5.1"].lines if line.kind == "rule"]
    assert rules == [
        (1, "1> if D100 expires:"),
        (2, "2> close; or"),
        (3, "3> ring the bell."),
        (2, "continued without a marker"),
    ]


def test_level_above_nine_is_read():  # TS 38.331 version 16.1.0 has a level 10
    line = make_line("Normal", "10> ring the bell")
    assert line and (line.kind, line.depth) == ("rule", 10)


def test_text_is_indented_by_depth(clauses):
    assert "\n      3> ring the bell." in clauses["5.1"].text


def test_notes_tables_and_asn1_are_kept_apart(clauses):
    kinds = {line.text: line.kind for clause in clauses.values() for line in clause.lines}
    assert kinds["NOTE: Bells are optional."] == "note"
    assert kinds["D100 | Stops on close"] == "table"
    assert kinds["  door ::= SEQUENCE {"] == "asn1"


def test_headings_that_lost_their_word_style_are_found(clauses):
    assert clauses["5.2"].parent == "5"
    assert clauses["5.2.1"].parent == "5.2"
    assert "no tab" in clauses["5.2.1"].text
    assert clauses["5.2 (2)/LostMessage"].parent == "5.2 (2)"


def test_repeated_number_keeps_both_clauses(clauses):
    assert {"5.2", "5.2 (2)"} <= clauses.keys()


def test_unnumbered_heading_is_named_after_its_parent(clauses):
    assert clauses["5.2 (2)/DoorMessage"].title == "DoorMessage"


def test_cover_text_is_not_a_clause(clauses):
    assert not any("Cover text" in clause.text for clause in clauses.values())


def test_tracked_changes_give_old_and_new_text():
    paragraph = new_document().add_paragraph("stop D100")
    track(paragraph, "del", " if open")
    track(paragraph, "ins", ", if running")
    assert paragraph_text(paragraph._p, "old") == "stop D100 if open"
    assert paragraph_text(paragraph._p, "new") == "stop D100, if running"


@pytest.mark.parametrize(
    ("code", "name"), [("j50", "19.5.0"), ("ib0", "18.11.0"), ("gm0", "16.22.0")]
)
def test_version_codes(code, name):
    assert version_name(code) == name
    assert version_code(name) == code


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("5.3.5.12a.1.1\tIP Address Release", ("5.3.5.12a.1.1", "IP Address Release")),
        ("Annex A (informative):\tGuidelines", ("Annex A", "Guidelines")),
        ("A.4.3.6\tLists", ("A.4.3.6", "Lists")),
        ("5.3.5.13b1\tSCG activation", ("5.3.5.13b1", "SCG activation")),
        ("–\tSIB23", ("6.3.1/SIB23", "SIB23")),
    ],
)
def test_split_heading(text, expected):
    assert split_heading(text, "6.3.1") == expected


@pytest.mark.parametrize(("day", "accepted"), [((2026, 12, 18), True), ((1980, 1, 1), False)])
def test_a_version_without_a_believable_date_is_refused(tmp_path, monkeypatch, day, accepted):
    monkeypatch.setattr(spec, "DATA", tmp_path)
    (tmp_path / "raw").mkdir()
    (tmp_path / "interim").mkdir()
    (tmp_path / "interim/crs_38331.csv").write_text(
        "Version-new,TSG-level status,Date\n19.5.0,approved,2026-11-26\n"
    )
    word = io.BytesIO()
    new_document().save(word)
    with zipfile.ZipFile(tmp_path / "raw/38331-j50.zip", "w") as archive:
        archive.writestr(zipfile.ZipInfo("38331-j50.docx", (*day, 0, 0, 0)), word.getvalue())
    if accepted:
        assert spec.open_docx("j50")[1] == "2026-12-18"
    else:
        with pytest.raises(ValueError, match="before the version could exist"):
            spec.open_docx("j50")
