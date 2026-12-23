"""MCP server with four read-only tools over TS 38.331 and its change requests.

Usage: python -m specradar.server [--as-of 2026-06-30]

--as-of is the leak guard. With it, the tools behave as they would have on that day: later
versions and later change requests do not exist. Only the program that starts the server can set
it. The model never sees the date, and a refusal reads exactly like a clause that never existed.
"""

import argparse
import difflib
import re
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from specradar import crs, graph
from specradar.download import NotFound, SourceUnavailable, fetch, spec_url
from specradar.spec import (
    DATA,
    NUMBER,
    Clause,
    clauses_path,
    load,
    parse_version,
    published,
    version_code,
)

MAX_CHARS = 80_000  # the longest procedure, 5.3.5.3, has about 60,000
server = FastMCP(
    "specradar",
    instructions="Read clauses of the 5G RRC specification (3GPP TS 38.331) and their history.",
    log_level="WARNING",
)
_as_of: str | None = None


def set_as_of(day: str | None) -> None:
    global _as_of
    if day is not None and not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        raise ValueError(f"--as-of must look like 2026-06-30, not {day!r}")
    _as_of = day


def clauses_of(version: str) -> dict[str, Clause]:
    """Every clause of a version, or a tool error. All tools read the spec through this gate."""
    # 3GPP writes each part as one digit or letter, so 35 is the highest.
    if not re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{1,2}", version) or any(
        int(part) > 35 for part in version.split(".")
    ):
        raise ToolError(f"bad_input: version must look like 19.4.0, not {version!r}")
    code = version_code(version)
    if not clauses_path(code).exists():
        try:
            fetch(spec_url(code), DATA / f"raw/38331-{code}.zip")
        except NotFound as error:
            raise ToolError(f"not_found: there is no version {version}") from error
        except SourceUnavailable as error:
            raise ToolError(
                "source_unavailable: the 3GPP server did not answer, try later"
            ) from error
        parse_version(code)
    if _as_of and published(code) > _as_of:
        raise ToolError(f"not_found: there is no version {version}")
    return load(code)


def _clause(clause: str, version: str) -> Clause:
    if not re.fullmatch(
        rf"({NUMBER}|\d+|[A-Z]\.{NUMBER}|[A-Z]\.\d+|Annex [A-Z])( \(\d\))?(/.+)?", clause
    ):
        raise ToolError(f"bad_input: clause must look like 5.3.7.2, not {clause!r}")
    clauses = clauses_of(version)
    if clause not in clauses:
        raise ToolError(f"not_found: version {version} has no clause {clause}")
    return clauses[clause]


@server.tool()
def get_clause(clause: str, version: str) -> str:
    """Get the text of one clause. Indentation shows how conditions are nested.

    Args:
        clause: Clause number, such as "5.3.7.2", or "6.2.2/RRCReconfiguration" for a message.
        version: Specification version, such as "19.4.0".
    """
    found = _clause(clause, version)
    children = [c.heading for c in clauses_of(version).values() if c.parent == clause]
    text = f"{found.heading}\n{found.text}".rstrip()
    if len(text) > MAX_CHARS:
        text = f"{text[:MAX_CHARS]}\n[cut: {len(text) - MAX_CHARS} more characters]"
    return text + ("\n\nSubclauses:\n" + "\n".join(children) if children else "")


@server.tool()
def diff_versions(clause: str, old: str, new: str) -> dict[str, list[str]]:
    """List the lines added to and removed from one clause between two versions.

    Args:
        clause: Clause number, such as "5.3.7.2".
        old: Earlier version, such as "19.3.0".
        new: Later version, such as "19.4.0".
    """
    before, after = (_clause(clause, version).text.splitlines() for version in (old, new))
    changes = [d for d in difflib.ndiff(before, after) if d[0] in "+-"]
    return {
        "added": [d[2:].strip() for d in changes if d[0] == "+"],
        "removed": [d[2:].strip() for d in changes if d[0] == "-"],
    }


@server.tool()
def find_crs(clause: str, after: str) -> dict[str, Any]:
    """Find approved corrections that changed one clause or its subclauses.

    Args:
        clause: Clause number, such as "5.3.7.2".
        after: Only corrections dated after this day, such as "2025-12-31".
    """
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", after):
        raise ToolError(f"bad_input: after must look like 2025-12-31, not {after!r}")
    if not crs.CHANGE_REQUESTS.exists():
        raise ToolError("source_unavailable: no change requests have been downloaded yet")
    visible = [r for r in crs.load() if after < r.date and (not _as_of or r.date <= _as_of)]
    found = [
        {
            "number": request.number,
            "title": request.title,
            "release": request.release,
            "date": request.date,
            "applied_in": request.version_to,
            "reason": request.reason,
            "changes": [
                {"clause": c.clause, "old": c.old, "new": c.new}
                for c in request.changes
                if within(c.clause, clause)
            ],
        }
        for request in visible
        if any(within(name, clause) for name in touched(request))
    ]
    # The count shows that a search really happened, so an empty list is an answer.
    return {"corrections_searched": len(visible), "found": found}


def touched(request: crs.ChangeRequest) -> set[str]:
    return {c.clause for c in request.changes if c.clause} or set(request.clauses_affected)


def within(name: str, clause: str) -> bool:
    return name == clause or name.startswith((f"{clause}.", f"{clause}/"))


@server.tool()
def trace_references(clause: str, version: str) -> dict[str, Any]:
    """List the clauses, messages and timers one clause mentions, and where each timer is handled.

    Args:
        clause: Clause number, such as "5.3.7.2".
        version: Specification version, such as "19.4.0".
    """
    found, clauses = _clause(clause, version), clauses_of(version)
    procedures = [c for n, c in clauses.items() if n.startswith("5.")]
    words = set(re.findall(r"\w+", found.text))
    return {
        "clauses": {n: clauses[n].title for n in graph.references(found.text, clauses)},
        "messages": sorted(graph.message_names(clauses) & words),
        "timers": {
            timer: {
                action: [c.number for c in procedures if (action, timer) in graph.actions_of(c)]
                for action in ("startsTimer", "stopsTimer", "handlesExpiry")
            }
            for timer in graph.timers(found.text)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="SpecRadar MCP server (stdio)")
    parser.add_argument("--as-of", help="hide everything published after this day")
    set_as_of(parser.parse_args().as_of)
    server.run()


if __name__ == "__main__":
    main()
