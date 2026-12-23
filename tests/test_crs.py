import pytest
from docx_builder import cover, new_document, track, zipped

from specradar.crs import BadChangeRequest, Change, read, split_clauses

ROW = {
    "CR number": "0042",
    "Revision": "-",
    "Subject": "Correction on door closing",
    "Category": "F",
    "Release": "Rel-10",
    "Version-current": "10.0.0",
    "Version-new": "10.1.0",
    "Date": "2026-08-01",
    "Meeting WG-level": "3GPPRAN2#135",
    "WG Tdoc": "R2-0000001",
}


def change_request(number="0042", reason="The rule is silent when the door is open."):
    document = new_document()
    cover(document, x=f"99.001 CR {number} rev 1 Current version: 10.0.0")
    cover(document, Reason_for_change=reason, Summary_of_change="Add the missing case.")
    cover(document, **{"Consequences_if not approved:": "Doors stay open."})
    cover(document, **{"Clauses affected:": "5.1, 6.2.2"})
    document.add_paragraph("5.1\tDoor timer", "Heading 2")
    document.add_paragraph("1>\tunchanged;", "B1")
    edited = document.add_paragraph("1>\tstop D100", "B1")
    track(edited, "ins", ", if running")
    added = document.add_paragraph(style="B1")
    track(added, "ins", "1> ring the bell.")
    document.add_paragraph("6.2.2\tMessages", "Heading 3")
    document.add_paragraph("–\tDoorMessage", "Heading 4")
    removed = document.add_paragraph()
    track(removed, "del", "obsolete text")
    return document


def test_reads_cover_and_changes():
    request = read(ROW, zipped(change_request()))
    assert request.reason == "The rule is silent when the door is open."
    assert request.summary == "Add the missing case."
    assert request.consequences == "Doors stay open."
    assert request.clauses_affected == ["5.1", "6.2.2"]
    assert request.changes == [
        Change("5.1", "1> stop D100", "1> stop D100, if running"),
        Change("5.1", "", "1> ring the bell."),
        Change("6.2.2/DoorMessage", "obsolete text", ""),
    ]


def test_wrong_change_request_is_an_error():
    with pytest.raises(BadChangeRequest, match="expected 0042"):
        read(ROW, zipped(change_request(number="0043")))


def test_missing_reason_is_an_error():
    with pytest.raises(BadChangeRequest, match="no reason"):
        read(ROW, zipped(change_request(reason="")))


def test_old_word_format_is_an_error():
    with pytest.raises(BadChangeRequest, match=r"\.doc"):
        read(ROW, zipped(change_request(), "cr.doc"))


def test_split_clauses():
    assert split_clauses("5.3.5.1, 5.3.7.2 and 6.3.2; 5.5a.1, A.4.3, SIB1") == [
        "5.3.5.1", "5.3.7.2", "6.3.2", "5.5a.1", "A.4.3",
    ]  # fmt: skip
