import csv
import re

import pytest

from specradar import evaluate as e
from specradar import search
from specradar.scripted import ScriptedModel

CASE = {"version": "19.4.0", "clause": "5.1.2", "use": "yes", "kind": "gap", "why": "made up"}


@pytest.fixture
def cases(door, tmp_path, monkeypatch):
    """One corrected problem, one clause without a known fix, one excluded correction."""
    monkeypatch.setattr(e, "CASES", tmp_path / "evals")
    monkeypatch.setattr(e, "RESULTS", tmp_path / "evals/results")
    # The embedding model is a large download, and this test is not about search quality.
    monkeypatch.setattr(search, "combined_search", search.keyword_search)
    left_out = {**CASE, "correction": "0103", "use": "no"}
    e.write_rows(e.CASES / "final_test.csv", [{**CASE, "correction": "0102"}, left_out])
    e.write_rows(e.CASES / "no_known_fix.csv", [{**CASE, "correction": "", "clause": "5.1.1"}])
    return e.CASES


async def test_whole_evaluation(cases, model, capsys):
    await e.run("final_test", model)
    assert e.score("final_test") == {"plain": 1, "rag": 1, "full": 1, "no_challenge": 1}
    table = capsys.readouterr().out
    assert re.search(r"^plain +1/1 = 100% \(21% to 100%\) +4\.0 ", table, re.MULTILINE)
    assert re.search(r"^full +1/1 = 100% \(21% to 100%\) +2\.0 ", table, re.MULTILINE)
    assert re.search(r"^no_challenge +1/1 = 100% \(21% to 100%\) +3\.0 ", table, re.MULTILINE)
    assert "Invented quotes: {'plain': 3, 'rag': 3, 'full': 3}" in table


async def test_finished_answers_are_not_asked_again(cases, model):
    await e.run("final_test", model)
    await e.run("final_test", ScriptedModel(script={}))  # asking this model would fail


async def test_published_results_hold_no_specification_text(cases, model):
    await e.run("final_test", model)
    for path in e.RESULTS.glob("*.csv"):
        with path.open() as handle:
            for row in csv.DictReader(handle):
                assert all(re.fullmatch(r"[\w./-]*", value) for value in row.values()), row


async def test_failed_runs_count_as_not_found_and_are_shown(cases, script, capsys):
    script["Findings"][0]["stop_reason"] = "refusal"
    await e.run("final_test", ScriptedModel(script=script))
    assert e.score("final_test") == {}
    assert "Runs without an answer: {'plain': 3, 'rag': 3, 'full': 3}" in capsys.readouterr().out


async def test_labels_measure_the_judge_and_the_precision(cases, model, monkeypatch, capsys):
    await e.run("final_test", model)
    # This person calls every finding the same problem as the correction, but none of them real.
    monkeypatch.setattr("builtins.input", lambda text: "y" if text.startswith("Same") else "n")
    e.label("final_test", count=6)
    labels = e.read_rows(e.RESULTS / "final_test_labels.csv")
    assert len(labels) == 6
    capsys.readouterr()
    e.score("final_test")
    table = capsys.readouterr().out
    matched_by_the_judge = sum(row["id"] == "F1" for row in labels)
    assert f"Judge agrees with a person: {matched_by_the_judge}/6 = " in table
    assert re.search(r"Real findings, plain: 0/\d = 0%", table)

    monkeypatch.setattr("builtins.input", None)  # asking again would fail: all six are saved
    e.label("final_test", count=6)


def test_choosing_clauses_without_a_known_fix(door):
    case = e.Case("0102", "19.4.0", "5.1.2", "0102")
    # 5.1.3 is the closest in length, but correction 0101 changed it. 5.1.1 never changed.
    assert [row["clause"] for row in e.no_known_fix_cases([case])] == ["5.1.1"]


def test_development_cases_need_an_older_correction_in_scope(door):
    assert e.development_cases() == []


def test_plan_counts_calls_without_a_model(cases):
    assert "1 cases x 3 systems x 3 runs" in e.plan("final_test")


@pytest.mark.parametrize(
    ("hits", "total", "low", "high"),
    [(23, 46, 0.36, 0.64), (0, 46, 0.0, 0.08), (4, 8, 0.22, 0.78), (0, 0, 0.0, 1.0)],
)
def test_wilson(hits, total, low, high):
    assert e.wilson(hits, total) == pytest.approx((low, high), abs=0.005)


def test_sign_test():
    assert e.sign_test(5, 0) == pytest.approx(0.0625)
    assert e.sign_test(3, 3) == 1.0
    assert e.sign_test(0, 0) == 1.0
