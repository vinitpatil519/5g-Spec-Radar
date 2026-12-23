import csv
import re

import pytest

from specradar import lint
from specradar.crs import Change
from specradar.spec import Clause, Line


def spec(*rules, number="5.1", asn1="doorTimer-r16 Bell, knownName", extra=()):
    lines = [Line("rule", int(rule[0]), rule) for rule in rules]
    clauses = [Clause(number, "Door", "5", "19.0.0", "5.1 Door", lines)]
    clauses.append(Clause("6.2/DoorMessage", "DoorMessage", "6.2", "19.0.0", "–", []))
    clauses[-1].lines.append(Line("asn1", 0, asn1))
    clauses.append(Clause("7.4/VarDoorState", "VarDoorState", "7.4", "19.0.0", "–", []))
    return {c.number: c for c in [*clauses, *extra]}


def found(*rules, **options):
    return [(d.kind, d.name) for d in lint.defects(spec(*rules, **options))]


@pytest.mark.parametrize(
    "rule",
    [
        "1> start doorTimer and store it in VarDoorState;",  # defined with a release suffix
        "1> for all doorTimers:",  # plural
        "1> set the value to 3 dBm;",  # a unit
        "1> apply aN-Threshold;",  # stands for a1-Threshold, a2-Threshold and so on
        "1> use rrcTimerLTE as defined in TS 36.331;",  # another specification
        "1> re-establish the door-to-door connection;",  # plain English
    ],
)
def test_defined_names_and_plain_words_are_not_reported(rule):
    assert found(rule) == []


def test_undefined_names():
    assert found("1> start dorTimer and VarDoorStat;") == [
        ("undefined_name", "dorTimer"),
        ("undefined_name", "VarDoorStat"),
    ]


def test_undefined_clause():
    assert found("1> act as specified in 5.1.9;") == [("undefined_clause", "5.1.9")]
    assert found("1> act as specified in clause 5.1.9 of TS 38.321 [3];") == []


@pytest.mark.parametrize(
    ("rules", "defects"),
    [
        (("1> if closed:", "2> open;", "1> else:", "2> ring;"), 0),
        (("1> open;", "1> else:", "2> ring;"), 1),
        (("1> if closed:", "2> open;", "2> else:", "3> ring;"), 1),  # one level too deep
        (("1> if a:", "2> open;", "1> else if b:", "2> ring;", "1> else:", "2> wait;"), 0),
        (("1> if a:", "2> if b:", "3> open;", "1> if c:", "2> else:", "3> ring;"), 1),
    ],
)
def test_orphan_else(rules, defects):
    assert found(*rules).count(("orphan_else", "")) == defects


def test_closest_name():
    assert lint.closest("dorTimer", {"doorTimer", "bell"}) == "doorTimer"
    assert lint.closest("somethingElse", {"doorTimer", "bell"}) == ""


def test_history_follows_a_defect_until_it_is_removed(monkeypatch):
    versions = {
        "j00": spec("1> start dorTimer;", "1> stop belTimer;", "1> check lockState;"),
        "j10": spec("1> start doorTimer;", "1> stop belTimer;", "1> check lockState;"),
        "j20": spec(
            "1> start doorTimer;", "1> stop belTimer;", "1> check lockState;", asn1="lockState"
        ),
    }
    monkeypatch.setattr(lint, "load", versions.get)
    fates = {f.name: f for f in lint.follow(list(versions))}
    assert (fates["dorTimer"].removed_in, fates["dorTimer"].how) == ("19.1.0", "reworded")
    assert (fates["lockState"].removed_in, fates["lockState"].how) == ("19.2.0", "defined")
    assert (fates["belTimer"].last_seen, fates["belTimer"].removed_in) == ("19.2.0", "")


def test_saved_results_hold_no_specification_text():
    with lint.RESULTS.open() as handle:
        rows = list(csv.DictReader(handle))
    allowed = re.compile(r"[\w./-]*( \(\d\))?")  # names and numbers; "5.5a (2)" is a clause
    assert rows and all(allowed.fullmatch(value) for row in rows for value in row.values())


def test_a_correction_removes_a_defect_only_if_the_wrong_name_is_gone():
    defects = lint.defects(spec("1> start dorTimer;", "1> stop belTimer;"))
    fixed = Change("5.1", "1> start dorTimer;", "1> start doorTimer;")
    moved = Change("5.1", "1> stop belTimer;", "2> stop belTimer;")
    elsewhere = Change("5.2", "1> stop belTimer;", "1> stop bellTimer;")
    assert [d.name for d in lint.removed_by([fixed, moved, elsewhere], defects)] == ["dorTimer"]
