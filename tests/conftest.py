"""A made-up specification with two versions and two corrections, one of them after the leak day."""

import json
from dataclasses import asdict

import pytest

from specradar import crs, graph, search, server, spec
from specradar.crs import Change, ChangeRequest
from specradar.spec import Clause, Line

LEAK_DAY = "2026-06-30"  # version 19.4.0 is public on this day, version 19.5.0 is not


def clause(number, title, *rules, parent=None):
    lines = [Line("rule", int(rule[0]), rule) for rule in rules]
    return Clause(number, title, parent, "", f"{number} {title}", lines)


OLD = [
    clause("5", "Procedures"),
    clause("5.1", "Door opening", "1> start timer T900;", "2> as in clause 5.2:", parent="5"),
    clause("5.2", "T900 expiry", "1> if T900 expires:", "2> send DoorAlarm.", parent="5"),
    clause("6.2.2/DoorAlarm", "DoorAlarm", parent="5"),
]
NEW = [
    *OLD[:2],
    clause("5.2", "T900 expiry", *["1> if T900 expires:", "2> SECRET FIX."], parent="5"),
    OLD[3],
]
CORRECTIONS = [
    ChangeRequest("0001", "0", "Early fix", "F", "Rel-19", "19.3.0", "19.4.0", "2026-03-01", "", "",
                  reason="Known problem.", changes=[Change("5.2", "x", "y")]),
    ChangeRequest("0002", "0", "SECRET", "F", "Rel-19", "19.4.0", "19.5.0", "2026-11-01", "", "",
                  reason="SECRET reason.", changes=[Change("5.2", "2> send DoorAlarm.", "2> SECRET FIX.")]),
]  # fmt: skip


@pytest.fixture
def made_up_data(tmp_path, monkeypatch):
    interim = tmp_path / "interim"
    interim.mkdir()
    for code, clauses in {"j40": OLD, "j50": NEW}.items():
        rows = [json.dumps(asdict(c)) + "\n" for c in clauses]
        (interim / f"clauses-{code}.jsonl").write_text("".join(rows))
    (interim / "versions.json").write_text(json.dumps({"j40": "2026-04-01", "j50": "2026-12-18"}))
    requests = [json.dumps(asdict(r)) + "\n" for r in CORRECTIONS]
    (interim / "change-requests.jsonl").write_text("".join(requests))
    for module in (spec, search, server):
        monkeypatch.setattr(module, "DATA", tmp_path)
    monkeypatch.setattr(crs, "CHANGE_REQUESTS", interim / "change-requests.jsonl")
    monkeypatch.setattr(graph, "VERSIONS", ["j40", "j50"])
    spec.load.cache_clear()
    crs.load.cache_clear()
    yield tmp_path
    spec.load.cache_clear()
    crs.load.cache_clear()
    server.set_as_of(None)
