"""Build the knowledge graph of clauses, timers, messages and change requests as RDF.

Usage: python -m specradar.graph   # build, check with SHACL, answer the SPARQL questions
"""

import json
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pyshacl
from rdflib import RDF, RDFS, Graph, Literal, Namespace, URIRef

from specradar import crs
from specradar.spec import (
    DATA,
    NUMBER,
    Clause,
    Line,
    clauses_path,
    load,
    version_code,
    version_name,
)

SR = Namespace("https://specradar.example/ontology#")
ITEM = Namespace("https://specradar.example/id/")
SPEC = "38.331"
# One release line, oldest first, so that "changed since the previous version" has a meaning.
VERSIONS = ["j10", "j20", "j30", "j40", "j50"]
GRAPH = DATA / "interim/graph.ttl"
ONTOLOGY = Path(__file__).with_name("ontology")

_LIST = rf"{NUMBER}(?:(?:, | and | or |, and |, or )(?:in )?(?:clause )?{NUMBER})*"
_OTHER_SPEC = re.compile(
    rf"TS \d+\.\d+(?:-\d+)? ?(?:\[\d+\])?,? ?(?:in )?(?:sub-?)?clauses? {_LIST}"
    rf"|(?:sub-?)?clauses? {_LIST} (?:of|in) (?:the )?TS \d+\.\d+"
    rf"|TS \d+\.\d+(?:-\d+)?"
)
_TIMER = re.compile(r"\bT\d{3}[a-z]?\b")
_TIMER_ACTIONS = {
    "startsTimer": re.compile(r"\b(?:re)?start(?:s|ed|ing)?\b(?![^;:.]*\bnot\b)[^;:.]*?\bT\d{3}"),
    "stopsTimer": re.compile(r"\bstop(?:s|ped|ping)?\b[^;:.]*?\bT\d{3}"),
    "handlesExpiry": re.compile(r"\bT\d{3}[a-z]?\b[^;:.]*\bexpir|\bexpir\w* of [^;:.]*\bT\d{3}"),
}


def references(text: str, known: Iterable[str]) -> list[str]:
    """Clauses of this same specification that the text points to, in order of appearance."""
    own = _OTHER_SPEC.sub(" ", text)
    known = set(known)
    return list(dict.fromkeys(n for n in re.findall(rf"(?<![\w.]){NUMBER}", own) if n in known))


def timers(text: str) -> list[str]:
    return sorted(set(_TIMER.findall(text)))


def actions_of(clause: Clause) -> frozenset[tuple[str, str]]:
    """(action, timer) pairs stated by one clause, such as ("startsTimer", "T304")."""
    return _actions_of(tuple(clause.lines))


@cache
def _actions_of(lines: tuple[Line, ...]) -> frozenset[tuple[str, str]]:
    return frozenset(timer_actions(lines))


def timer_actions(lines: Iterable[Line]) -> Iterator[tuple[str, str]]:
    for line in lines:
        if line.kind not in ("rule", "text"):
            continue
        for action, pattern in _TIMER_ACTIONS.items():
            for match in pattern.finditer(line.text):
                # "stop timer T310, T312 and T304, if running" names several timers.
                rest = re.split(r"[;:.]|, if|\bif\b", line.text[match.start() :])[0]
                found = timers(rest) if action != "handlesExpiry" else timers(match[0])
                yield from ((action, timer) for timer in found)


def message_names(clauses: Iterable[str]) -> set[str]:
    """RRC messages are the unnumbered headings below 'Message definitions'."""
    return {n.split("/", 1)[1] for n in clauses if n.startswith("6.2.2/")}


def clause_node(number: str, version: str) -> URIRef:
    return ITEM[f"clause/{version}/{quote(number, safe='/')}"]


def request_node(number: str) -> URIRef:
    return ITEM[f"cr/{number}"]


def add_version(graph: Graph, code: str, previous: str | None) -> None:
    version = version_name(code)
    clauses = load(code)
    before = load(previous) if previous else {}
    messages = message_names(clauses)
    node = ITEM[f"version/{version}"]
    graph.add((node, RDF.type, SR.Version))
    graph.add((node, RDFS.label, Literal(version)))
    graph.add((node, SR.partOf, ITEM[f"spec/{SPEC}"]))
    for name in messages:
        graph.add((ITEM[f"message/{name}"], RDF.type, SR.Message))
        graph.add((ITEM[f"message/{name}"], RDFS.label, Literal(name)))
    for number, clause in clauses.items():
        this = clause_node(number, version)
        graph.add((this, RDF.type, SR.Clause))
        if number.startswith("5.") and number.count(".") == 2:
            graph.add((this, RDF.type, SR.Procedure))
        graph.add((this, SR.number, Literal(number)))
        graph.add((this, SR.title, Literal(clause.title)))
        graph.add((this, SR.inVersion, node))
        if clause.parent:
            graph.add((this, SR.partOf, clause_node(clause.parent, version)))
        if previous and (number not in before or before[number].text != clause.text):
            graph.add((this, SR.changedSince, ITEM[f"version/{version_name(previous)}"]))
        if not number.startswith("5"):
            continue  # links are only taken from procedure text, not from tables or annexes
        for target in references(clause.text, clauses):
            if target != number:
                graph.add((this, SR.refersTo, clause_node(target, version)))
        for name in messages.intersection(re.findall(r"\w+", clause.text)):
            graph.add((this, SR.refersTo, ITEM[f"message/{name}"]))
        for action, timer in actions_of(clause):
            timer_node = ITEM[f"timer/{timer}"]
            graph.add((timer_node, RDF.type, SR.Timer))
            graph.add((timer_node, RDFS.label, Literal(timer)))
            graph.add((this, SR[action], timer_node))


def add_change_request(graph: Graph, request: crs.ChangeRequest) -> None:
    node = request_node(request.number)
    clauses = load(version_code(request.version_from))
    graph.add((node, RDF.type, SR.ChangeRequest))
    graph.add((node, RDFS.label, Literal(f"CR {request.number}: {request.title}")))
    graph.add((node, SR.category, Literal(request.category)))
    graph.add((node, SR.date, Literal(request.date)))
    graph.add((node, SR.appliedIn, ITEM[f"version/{request.version_to}"]))
    named = {change.clause for change in request.changes if change.clause}
    for name in named or set(request.clauses_affected):
        if number := crs.resolve(name, clauses):
            graph.add((node, SR.affectsClause, clause_node(number, request.version_from)))


def add_findings(graph: Graph, state: Mapping[str, Any]) -> None:
    """Add what a person accepted in one agent run."""
    for finding in state["reviewed"]:
        if finding["decision"] == "reject":
            continue
        node = ITEM[f"finding/{state['version']}/{state['clause']}/{finding['id']}"]
        graph.add((node, RDF.type, SR.Finding))
        graph.add((node, RDFS.label, Literal(finding["problem"])))
        graph.add((node, SR.about, clause_node(state["clause"], state["version"])))
        graph.add((node, SR.label, Literal(finding["label"])))
        if fix := finding["fixed_by"]:
            graph.add((node, SR.fixedBy, request_node(fix["correction"])))


def build() -> Graph:
    graph = Graph()
    graph.bind("sr", SR)
    graph.parse(ONTOLOGY / "ontology.ttl")
    graph.add((ITEM[f"spec/{SPEC}"], RDF.type, SR.Specification))
    for previous, code in zip([None, *VERSIONS], VERSIONS, strict=False):
        add_version(graph, code, previous)
    names = {version_name(code) for code in VERSIONS}
    for request in crs.load():
        if {request.version_from, request.version_to} <= names:
            add_change_request(graph, request)
    for path in sorted((DATA / "reports").glob("*.json")):
        state = json.loads(path.read_text())
        if state["version"] in names:
            add_findings(graph, state)
    return graph


def check(graph: Graph) -> tuple[bool, str]:
    """Run the SHACL rules. Warnings are reported but do not fail the check."""
    conforms, _, report = pyshacl.validate(
        graph, shacl_graph=str(ONTOLOGY / "shapes.ttl"), allow_warnings=True
    )
    return bool(conforms), str(report)


def ask(graph: Graph, question: str) -> list[tuple[str, ...]]:
    """Run one of the saved SPARQL questions, for example "timer_without_expiry"."""
    query = (ONTOLOGY / f"{question}.rq").read_text()
    return [tuple(str(value) for value in row) for row in graph.query(query)]  # type: ignore[union-attr]


def main() -> None:
    missing = [code for code in VERSIONS if not clauses_path(code).exists()]
    if missing:
        sys.exit(f"parse these versions first: python -m specradar.spec {' '.join(missing)}")
    graph = build()
    graph.serialize(GRAPH)
    print(f"{len(graph)} facts written to {GRAPH}")
    conforms, report = check(graph)
    print(report if "Validation Result" in report else "SHACL: no problems")
    for query in sorted(ONTOLOGY.glob("*.rq")):
        rows = ask(graph, query.stem)
        print(f"\n{query.stem} ({len(rows)} rows)")
        for row in rows[:15]:
            print("  " + " | ".join(row))
    if not conforms:
        sys.exit("the graph breaks a SHACL rule")


if __name__ == "__main__":
    main()
