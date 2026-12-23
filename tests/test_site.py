"""The website may only show what the saved results say."""

import re
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import site_data


def test_example_on_the_page_has_four_mistakes_and_two_suggestions():
    found = site_data.example()["found"]
    assert [r["mark"] for r in found] == ["acessCode", "5.1.4", "unlockTimmer", "else:"]
    assert [r["fix"] for r in found if r["fix"]] == ["accessCode", "unlockTimer"]


def test_numbers_on_the_page_agree_with_the_saved_table():
    facts = site_data.facts()
    table = Path("evals/results/lint.txt").read_text()
    total = re.findall(r"^all +(\d+) +(\d+) +(\d+) +(\d+)", table, re.MULTILINE)[0]
    left = facts["real"] - facts["fixed"]
    assert [facts["flagged"], facts["real"], facts["fixed"], left] == [int(n) for n in total]


def test_every_placeholder_of_the_page_has_a_value():
    known = {*site_data.facts(), "open"}
    page = Path("site/index.html").read_text()
    text = Path("site/llms.template.txt").read_text()
    assert set(re.findall(r"\{\{(\w+)\}\}", page)) <= known
    assert set(re.findall(r"\{(\w+)\}", text)) <= known
