import json
import os
import sys

import httpx
import pytest
from conftest import LEAK_DAY
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session as connect

from specradar import download, server


async def call(tool, **arguments):
    async with connect(server.server._mcp_server) as client:
        result = await client.call_tool(tool, arguments)
    text = "\n".join(c.text for c in result.content)
    return result.isError, text


async def test_get_clause_keeps_nesting(made_up_data):
    failed, text = await call("get_clause", clause="5.2", version="19.4.0")
    assert not failed
    assert text == "5.2 T900 expiry\n  1> if T900 expires:\n    2> send DoorAlarm."


async def test_get_clause_lists_subclauses(made_up_data):
    _, text = await call("get_clause", clause="5", version="19.4.0")
    assert "Subclauses:\n5.1 Door opening\n5.2 T900 expiry" in text


async def test_diff_versions(made_up_data):
    _, text = await call("diff_versions", clause="5.2", old="19.4.0", new="19.5.0")
    assert json.loads(text) == {"added": ["2> SECRET FIX."], "removed": ["2> send DoorAlarm."]}


async def test_find_crs(made_up_data):
    _, text = await call("find_crs", clause="5", after="2026-01-01")
    found = json.loads(text)
    assert found["corrections_searched"] == 2
    assert [r["number"] for r in found["found"]] == ["0001", "0002"]


async def test_find_crs_does_not_mix_up_similar_numbers(made_up_data):
    _, text = await call("find_crs", clause="5.20", after="2026-01-01")
    assert json.loads(text) == {"corrections_searched": 2, "found": []}


async def test_trace_references_shows_where_the_timer_is_handled(made_up_data):
    _, text = await call("trace_references", clause="5.1", version="19.4.0")
    found = json.loads(text)
    assert found["clauses"] == {"5.2": "T900 expiry"}
    assert found["timers"]["T900"] == {
        "startsTimer": ["5.1"], "stopsTimer": [], "handlesExpiry": ["5.2"],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("tool", "arguments", "error"),
    [
        ("get_clause", {"clause": "5.9", "version": "19.4.0"}, "not_found"),
        ("get_clause", {"clause": "../../etc", "version": "19.4.0"}, "bad_input"),
        ("get_clause", {"clause": "5.2", "version": "latest"}, "bad_input"),
        ("find_crs", {"clause": "5.2", "after": "June"}, "bad_input"),
    ],
)
async def test_errors_are_named(made_up_data, tool, arguments, error):
    failed, text = await call(tool, **arguments)
    assert failed and error in text


async def test_unknown_version_on_the_3gpp_server(made_up_data, monkeypatch):
    def missing(url, **_):
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", missing)
    failed, text = await call("get_clause", clause="5.2", version="19.9.0")
    assert failed and "not_found" in text


async def test_timeout_is_retried_and_then_reported(made_up_data, monkeypatch):
    calls = []

    def slow(url, **_):
        calls.append(url)
        raise httpx.ReadTimeout("too slow")

    monkeypatch.setattr(httpx, "get", slow)
    monkeypatch.setattr(download._get.retry, "sleep", lambda _: None)
    failed, text = await call("get_clause", clause="5.2", version="19.9.0")
    assert failed and "source_unavailable" in text
    assert len(calls) == 4


# The leak guard


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_clause", {"clause": "5.2", "version": "19.5.0"}),
        ("diff_versions", {"clause": "5.2", "old": "19.4.0", "new": "19.5.0"}),
        ("diff_versions", {"clause": "5.2", "old": "19.5.0", "new": "19.4.0"}),
        ("trace_references", {"clause": "5.2", "version": "19.5.0"}),
    ],
)
async def test_a_hunting_run_cannot_read_a_later_version(made_up_data, tool, arguments):
    server.set_as_of(LEAK_DAY)
    failed, text = await call(tool, **arguments)
    assert failed and "SECRET" not in text
    assert "not_found: there is no version 19.5.0" in text
    assert LEAK_DAY not in text  # the refusal must not tell the model about the guard


async def test_a_hunting_run_cannot_find_a_later_correction(made_up_data):
    server.set_as_of(LEAK_DAY)
    _, text = await call("find_crs", clause="5.2", after="2000-01-01")
    assert "SECRET" not in text
    found = json.loads(text)
    assert found["corrections_searched"] == 1
    assert [r["number"] for r in found["found"]] == ["0001"]


async def test_no_tool_lets_the_model_set_the_date():
    async with connect(server.server._mcp_server) as client:
        tools = (await client.list_tools()).tools
    assert len(tools) == 4
    assert not any("as_of" in json.dumps(tool.inputSchema) for tool in tools)


async def test_leak_guard_holds_in_a_real_server_process(made_up_data):
    """The same check through stdio, started the way the evaluation starts it."""
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "specradar.server", "--as-of", LEAK_DAY],
        env={**os.environ, "SPECRADAR_DATA": str(made_up_data)},
    )
    async with stdio_client(parameters) as streams, ClientSession(*streams) as client:
        await client.initialize()
        arguments = {"clause": "5.2", "version": "19.5.0"}
        hidden = await client.call_tool("get_clause", arguments)
        visible = await client.call_tool("get_clause", arguments | {"version": "19.4.0"})
    assert hidden.isError and "SECRET" not in str(hidden.content)
    assert not visible.isError
