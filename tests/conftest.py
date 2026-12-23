"""The made-up door lock specification from examples/door, copied to a temporary folder.

Version 19.4.0 is public on LEAK_DAY. Version 19.5.0 and corrections 0102 and 0103 come later.
"""

import json
import os
import shutil
from pathlib import Path

import pytest

# CI has no downloaded specifications, so no test may use the ones on this computer.
os.environ["SPECRADAR_DATA"] = "no-data-in-tests"

from specradar import crs, evaluate, graph, lint, search, server, spec
from specradar.scripted import ScriptedModel

EXAMPLE = Path(__file__).parent.parent / "examples/door"
LEAK_DAY = "2026-06-30"
LATER = ("alreadyOpen", "unlockDuration", "0102", "0103", "stay silent")  # words of the answer


@pytest.fixture
def door(tmp_path, monkeypatch):
    shutil.copytree(EXAMPLE, tmp_path, dirs_exist_ok=True)
    for module in (spec, search, server, graph, lint, evaluate):
        monkeypatch.setattr(module, "DATA", tmp_path)
    monkeypatch.setattr(crs, "CHANGE_REQUESTS", tmp_path / "interim/change-requests.jsonl")
    monkeypatch.setattr(graph, "VERSIONS", ["j40", "j50"])
    spec.load.cache_clear()
    crs.load.cache_clear()
    yield tmp_path
    spec.load.cache_clear()
    crs.load.cache_clear()
    server.set_as_of(None)


@pytest.fixture
def script():
    return json.loads((EXAMPLE / "script.json").read_text())


@pytest.fixture
def model(script):
    return ScriptedModel(script=script)
