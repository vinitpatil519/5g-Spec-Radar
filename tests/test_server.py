import json
import os
import sys

import httpx
import pytest
from conftest import LATER, LEAK_DAY
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session as connect

from specradar import download, server

pytestmark = pytest.mark.usefixtures("door")


async def call(tool, **arguments):
    async with connect(server.server._mcp_server) as client:
        result = await client.call_tool(tool, arguments)
    return result.isError, "\n".join(c.text for c in result.content)


async def test_get_clause_keeps_nesting():
    failed, text = await call("get_clause", clause="5.1.3", version="19.4.0")
    assert not failed
    assert text.startswith(
        "5.1.3 T900 expiry\nThe lock shall:\n  1> if T900 expires:\n    2> engage"
    )
    assert "\n      3> send the LockFailure" in text


async def test_get_clause_lists_subclauses():
    _, text = await call("get_clause", clause="5.1", version="19.4.0")
    assert "Subclauses:\n5.1.1 General\n5.1.2 Reception" in text


async def test_diff_versions():
    _, text = await call("diff_versions", clause="5.1.2", old="19.4.0", new="19.5.0")
    changes = json.loads(text)
    assert "1> else:" in changes["added"]
    assert changes["removed"] == ["1> start timer T900 with the value unlockTime;"]


async def test_find_crs():
    _, text = await call("find_crs", clause="5.1", after="2026-01-01")
    found = json.loads(text)
    assert found["corrections_searched"] == 3
    assert [r["number"] for r in found["found"]] == ["0101", "0102", "0103"]


async def test_find_crs_does_not_mix_up_similar_numbers():
    _, text = await call("find_crs", clause="5.1.20", after="2026-01-01")
    assert json.loads(text) == {"corrections_searched": 3, "found": []}


async def test_trace_references_shows_where_the_timer_is_handled():
    _, text = await call("trace_references", clause="5.1.2", version="19.4.0")
    found = json.loads(text)
    assert found["clauses"] == {"5.1.3": "T900 expiry"}
    assert found["messages"] == ["UnlockComplete", "UnlockRequest"]
    assert found["timers"]["T900"] == {
        "startsTimer": ["5.1.2"], "stopsTimer": [], "handlesExpiry": ["5.1.3"],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("tool", "arguments", "error"),
    [
        ("get_clause", {"clause": "5.9", "version": "19.4.0"}, "not_found"),
        ("get_clause", {"clause": "../../etc", "version": "19.4.0"}, "bad_input"),
        ("get_clause", {"clause": "5.1.2", "version": "latest"}, "bad_input"),
        ("get_clause", {"clause": "5.1.2", "version": "99.1.0"}, "bad_input"),
        ("find_crs", {"clause": "5.1.2", "after": "June"}, "bad_input"),
    ],
)
async def test_errors_are_named(tool, arguments, error):
    failed, text = await call(tool, **arguments)
    assert failed and error in text


async def test_unknown_version_on_the_3gpp_server(monkeypatch):
    def missing(url, **_):
        return httpx.Response(404, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", missing)
    failed, text = await call("get_clause", clause="5.1.2", version="19.9.0")
    assert failed and "not_found" in text


async def test_timeout_is_retried_and_then_reported(monkeypatch):
    calls = []

    def slow(url, **_):
        calls.append(url)
        raise httpx.ReadTimeout("too slow")

    monkeypatch.setattr(httpx, "get", slow)
    monkeypatch.setattr(download._get.retry, "sleep", lambda _: None)
    failed, text = await call("get_clause", clause="5.1.2", version="19.9.0")
    assert failed and "source_unavailable" in text
    assert len(calls) == 4


# The leak guard


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_clause", {"clause": "5.1.2", "version": "19.5.0"}),
        ("diff_versions", {"clause": "5.1.2", "old": "19.4.0", "new": "19.5.0"}),
        ("diff_versions", {"clause": "5.1.2", "old": "19.5.0", "new": "19.4.0"}),
        ("trace_references", {"clause": "5.1.2", "version": "19.5.0"}),
    ],
)
async def test_a_hunting_run_cannot_read_a_later_version(tool, arguments):
    server.set_as_of(LEAK_DAY)
    failed, text = await call(tool, **arguments)
    assert failed and not any(word in text for word in LATER)
    assert "not_found: there is no version 19.5.0" in text
    assert LEAK_DAY not in text  # the refusal must not tell the model about the guard


async def test_a_hunting_run_cannot_find_a_later_correction():
    server.set_as_of(LEAK_DAY)
    _, text = await call("find_crs", clause="5", after="2000-01-01")
    assert not any(word in text for word in LATER)
    found = json.loads(text)
    assert found["corrections_searched"] == 1
    assert [r["number"] for r in found["found"]] == ["0101"]


async def test_no_tool_lets_the_model_set_the_date():
    async with connect(server.server._mcp_server) as client:
        tools = (await client.list_tools()).tools
    assert len(tools) == 4
    assert not any("as_of" in json.dumps(tool.inputSchema) for tool in tools)


async def test_leak_guard_holds_in_a_real_server_process(door):
    """The same check through stdio, started the way the agent starts it."""
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "specradar.server", "--as-of", LEAK_DAY],
        env={**os.environ, "SPECRADAR_DATA": str(door)},
    )
    async with stdio_client(parameters) as streams, ClientSession(*streams) as client:
        await client.initialize()
        arguments = {"clause": "5.1.2", "version": "19.5.0"}
        hidden = await client.call_tool("get_clause", arguments)
        visible = await client.call_tool("get_clause", arguments | {"version": "19.4.0"})
    assert hidden.isError and not any(word in str(hidden.content) for word in LATER)
    assert not visible.isError
