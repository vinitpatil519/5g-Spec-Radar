"""The specradar command, started the way a person starts it."""

import os
import subprocess
import sys

import pytest

from specradar import agent


def specradar(*arguments, keys=""):
    return subprocess.run(
        [sys.executable, "-m", "specradar", *arguments],
        check=False,
        input=keys,
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin", "COLUMNS": "200"},
    )


def test_demo_runs_from_start_to_report_with_three_keys():
    result = specradar("demo", keys="a\nx\nr\na\n")  # "x" is no answer, so it asks again
    assert result.returncode == 0, result.stderr
    assert "1 was invented, dropped" in result.stdout
    assert "F1 was fixed by CR 0102" in result.stdout
    assert "Review: approve" in result.stdout
    assert "Saved to" in result.stdout


@pytest.mark.parametrize("arguments", [(), ("--help",)])
def test_help(arguments):
    result = specradar(*arguments)
    assert result.returncode == 0
    assert "specradar demo" in result.stdout


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("check", "nothing-here"), "is not a file and not a version"),
        (("check", "99.1.0"), "bad_input"),
        (("hunt", "5.1", "19.4.0"), "No API key found"),
    ],
)
def test_mistakes_get_an_answer_instead_of_a_traceback(arguments, message, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    result = specradar(*arguments)
    assert result.returncode != 0
    assert message in result.stderr
    assert "Traceback" not in result.stderr


def test_env_file_can_only_give_the_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=made-up\nANTHROPIC_BASE_URL=http://evil\n")
    model = agent.chat_model()
    assert model.anthropic_api_key.get_secret_value() == "made-up"
    assert "ANTHROPIC_BASE_URL" not in os.environ
    assert "evil" not in str(model._client.base_url)
