from unittest.mock import patch

import pytest
from rdflib import RDF, Literal

from specradar import graph as g
from specradar.crs import Change, ChangeRequest
from specradar.spec import Clause, Line

KNOWN = {"5.1", "5.1.2", "5.3.7", "5.3.5.8.3", "5.7.3b.5", "8"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("as specified in clause 5.3.5.8.3; or", ["5.3.5.8.3"]),
        ("in accordance with 5.3.7.", ["5.3.7"]),
        ("clauses 5.1.2 and 5.7.3b.5", ["5.1.2", "5.7.3b.5"]),
        ("as specified in TS 38.322 [4], clause 5.1.2, and the channel", []),
        ("see clause 5.1.2 of TS 38.321", []),
        ("TS 36.331 [10], clause 5.3.7 or clause 5.1.2 here", []),
        ("clause 5.9.9 does not exist", []),
    ],
)
def test_references(text, expected):
    assert g.references(text, KNOWN) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1> start timer T304 for the cell;", {("startsTimer", "T304")}),
        ("1> stop timers T310, T312 and T304, if running;",
         {("stopsTimer", "T310"), ("stopsTimer", "T312"), ("stopsTimer", "T304")}),
        ("1> if T304 of the MCG expires; or", {("handlesExpiry", "T304")}),
        ("1> upon expiry of timer T301:", {("handlesExpiry", "T301")}),
        ("1> if T311 is running:", set()),
    ],
)  # fmt: skip
def test_timer_actions(text, expected):
    assert set(g.timer_actions([Line("rule", 1, text)])) == expected


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ("5.1", "5.1"),
        ("5.9", None),
        ("6.2.2/DoorMessage", "6.2.2/DoorMessage"),
        ("DoorMessage", "6.2.2/DoorMessage"),
        ("5.1/DoorMessage", "6.2.2/DoorMessage"),  # the CR left out the real parent heading
        ("Shared", None),  # two clauses have this name
        ("", None),
    ],
)
def test_resolve(printed, expected):
    clauses = ["5.1", "6.2.2/DoorMessage", "6.3/Shared", "6.4/Shared"]
    assert g.resolve(printed, clauses) == expected


def clause(number, *rules, parent=None):
    return Clause(
        number, "Doors", parent, "x", f"{number} Doors", [Line("rule", 1, r) for r in rules]
    )


@pytest.fixture
def small_graph():
    """Two versions: D-timer T900 is started in 5.1 and its expiry is handled only in 5.2."""
    old = [clause("5"), clause("5.1", "1> start timer T900;", parent="5"),
           clause("5.2", "1> if T900 expires:", parent="5")]  # fmt: skip
    new = [*old[:2], clause("5.2", "1> if T900 expires, ring;", parent="5"),
           clause("6.2.2/DoorOpen", parent="5")]  # fmt: skip
    versions = {"j40": old, "j50": new}
    request = ChangeRequest("0007", "0", "Ring", "F", "Rel-19", "19.4.0", "19.5.0", "2026-11-01", "", "",
                            changes=[Change("5.2", "a", "b")])  # fmt: skip
    with (
        patch.object(g, "VERSIONS", ["j40", "j50"]),
        patch.object(g, "load", lambda code: {c.number: c for c in versions[code]}),
        patch.object(g.crs, "load", return_value=[request]),
    ):
        yield g.build()


def test_small_graph_passes_every_shacl_rule(small_graph):
    conforms, report = g.check(small_graph)
    assert conforms, report


def test_change_request_without_a_clause_breaks_shacl(small_graph):
    small_graph.remove((g.request_node("0007"), g.SR.affectsClause, None))
    conforms, report = g.check(small_graph)
    assert not conforms and "must affect at least one clause" in report


def test_fixed_finding_must_name_its_change_request(small_graph):
    finding = g.ITEM["finding/1"]
    small_graph.add((finding, RDF.type, g.SR.Finding))
    small_graph.add((finding, g.SR.about, g.clause_node("5.2", "19.4.0")))
    small_graph.add((finding, g.SR.label, Literal("fixed_later")))
    assert not g.check(small_graph)[0]
    small_graph.add((finding, g.SR.fixedBy, g.request_node("0007")))
    conforms, report = g.check(small_graph)
    assert conforms, report


def test_sparql_questions(small_graph):
    assert g.ask(small_graph, "timer_without_expiry") == [("T900", "5.1", "5.2")]
    assert g.ask(small_graph, "most_changed")[0][:2] == ("5.2", "1")
