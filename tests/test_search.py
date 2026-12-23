import pytest

from specradar import search
from specradar.spec import Clause, Line


def test_tokens_split_identifiers_and_keep_them_whole():
    found = search.tokens("reconfigurationWithSync starts T304 (VarRLF-Report)")
    assert {"reconfigurationwithsync", "sync", "t304", "varrlf-report", "report"} <= set(found)


def test_chunks_repeat_the_heading_and_lose_nothing():
    lines = [Line("rule", 1, f"1> rule number {i} {'x' * 100}") for i in range(30)]
    clause = Clause("5.1", "Doors", None, "1", "5.1 Doors", lines)
    pieces = search.chunks(clause)
    assert len(pieces) > 1 and all(p.startswith("5.1 Doors\n") for p in pieces)
    assert all(any(line.text in piece for piece in pieces) for line in lines)


def test_combined_search_rewards_agreement(monkeypatch):
    monkeypatch.setattr(search, "keyword_search", lambda *_: ["a", "b", "c"])
    monkeypatch.setattr(search, "meaning_search", lambda *_: ["d", "b", "e"])
    assert search.combined_search("x", "q")[0] == "b"


def test_score():
    assert search.score(["x", "a"], {"a"}) == (1.0, 0.5, pytest.approx(0.6309, abs=1e-3))
    assert search.score(["x"], {"a"}) == (0.0, 0.0, 0.0)
