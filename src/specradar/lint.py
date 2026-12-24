"""Find mistakes that plain code can prove. No model: this is the baseline a model has to beat.

Usage:
    specradar check rules.txt    your own text, or a specification as .docx
    specradar check 19.5.0       one version of TS 38.331, downloaded if needed
    specradar check --history    which mistakes did 3GPP remove later?

Three checks. In a .docx they cover the procedures (clause 5):
    undefined_name    a field or variable that no ASN.1 in the document defines
    undefined_clause  a reference to a clause that this version does not have
    orphan_else       an "else" with no condition before it at its own level
"""

from __future__ import annotations

import argparse
import csv
import difflib
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import docx

from specradar.spec import (
    DATA,
    NUMBER,
    Clause,
    load,
    parse,
    published,
    read_text,
    version_name,
)

if TYPE_CHECKING:  # the website runs this file in the browser, without the download code
    from specradar.crs import Change

RESULTS = Path("evals/results/lint_history.csv")
VERSIONS = Path("evals/results/versions.csv")
LABELS = Path("evals/lint_labels.csv")

NAME = re.compile(r"(?<![\w-])(?:[a-z]|Var[A-Z])[A-Za-z0-9]*(?:-[A-Za-z0-9]+)*(?![\w-])")
REFERENCE = re.compile(rf"(?:clauses?|in|to|see|per|and|or|,) ({NUMBER})(?![\w-])")
CONDITION = re.compile(
    r"\d+> ?(else|otherwise|if|when|upon|for|unless|while|in case)\b", re.IGNORECASE
)
# Lines about LTE or positioning use names, and lines about other specs use clause numbers,
# that are defined elsewhere.
OTHER_NAMES = re.compile(r"36\.331|3[78]\.355|E-?UTRA|LTE|RRCConnection")
OTHER_SPEC = re.compile(r"\bTS\b|\bTR\b|\d\d\.\d{3}|\[\d+\]")


@dataclass(frozen=True)
class Defect:
    kind: str
    clause: str
    name: str  # the undefined name or clause; empty for orphan_else
    line: int  # position in the clause
    text: str  # specification text: for matching only, never written to a file


def defined_names(clauses: Mapping[str, Clause]) -> set[str]:
    names = {number.rsplit("/", 1)[-1] for number in clauses}  # headings such as VarRLF-Report
    for clause in clauses.values():
        for line in clause.lines:
            if line.kind == "asn1" or clause.number.startswith("6.5"):  # 6.5: Short Message bits
                names |= set(re.findall(r"[A-Za-z][A-Za-z0-9-]*[A-Za-z0-9]", line.text))
            elif clause.number == "3.2":  # abbreviations, such as eNB
                names.add(line.text.split()[0])
    return names | {without_release(name) for name in names}


def known_names(clauses: Mapping[str, Clause]) -> set[str]:
    """Defined names. If a document defines none, then every name that is not a likely slip."""
    names = defined_names(clauses)
    lines = [line for clause in clauses.values() for line in clause.lines]
    if any(line.kind == "asn1" for line in lines):
        return names
    uses = Counter(name for line in lines for name in NAME.findall(line.text))
    frequent = {name for name, count in uses.items() if count > 1}
    return names | frequent | {name for name in uses if not closest(name, frequent)}


def without_release(name: str) -> str:
    """fieldName-r16 and fieldName-r16-IEs are written as fieldName in the procedures."""
    return re.sub(r"-[rv]\d+\w*(-IEs)?$", "", name)


def defects(
    clauses: Mapping[str, Clause], names: set[str] | None = None, chapter: str = "5."
) -> list[Defect]:
    names = defined_names(clauses) if names is None else names
    found: dict[tuple[str, str, str], Defect] = {}
    for clause in clauses.values():
        if not clause.number.startswith(chapter):
            continue
        above: list[tuple[int, str]] = []  # the last rule at each open level
        for position, line in enumerate(clause.lines):
            hits = []
            if not OTHER_NAMES.search(line.text):
                hits += [("undefined_name", n) for n in unknown_names(line.text, names)]
            if not OTHER_SPEC.search(line.text):
                hits += [("undefined_clause", n) for n in unknown_clauses(line.text, clauses)]
            if line.kind == "rule":
                sibling = next((text for depth, text in above if depth == line.depth), "")
                is_else = re.match(r"\d+> ?(else|otherwise)\b", line.text, re.IGNORECASE)
                if is_else and not CONDITION.match(sibling):
                    hits.append(("orphan_else", ""))
                above = [(d, t) for d, t in above if d < line.depth] + [(line.depth, line.text)]
            elif line.kind != "note":
                above = []
            for kind, name in hits:
                key = (kind, clause.number, name or line.text)
                found.setdefault(key, Defect(kind, clause.number, name, position, line.text))
    return list(found.values())


def unknown_names(text: str, names: set[str]) -> Iterator[str]:
    for name in NAME.findall(text):
        camel = re.search(r"[a-z][A-Z]", name) and not re.match(r"[a-z]N-", name)  # aN-Threshold
        known = {name, name.removesuffix("s"), without_release(name)} & names
        if camel and len(name) > 4 and not known:  # shorter ones are units and terms: dBm, msgA
            yield name


def unknown_clauses(text: str, clauses: Mapping[str, Clause]) -> Iterator[str]:
    for number in REFERENCE.findall(text):
        if number.count(".") >= 2 and number not in clauses:
            yield number


def closest(name: str, names: set[str]) -> str:
    """The defined name that was probably meant, or an empty string."""
    near = [n for n in names if abs(len(n) - len(name)) <= 2 and n[0].lower() == name[0].lower()]
    return next(iter(difflib.get_close_matches(name, near, 1, 0.85)), "")


# Results for people


def explain(defect: Defect, names: set[str]) -> dict[str, Any]:
    """One result in plain words, with the text to mark and the text to write instead."""
    if defect.kind == "undefined_name":
        meant = closest(defect.name, names)
        message = f"{defect.name} is not defined." + (f" Did you mean {meant}?" if meant else "")
        return {"kind": defect.kind, "mark": defect.name, "fix": meant, "message": message}
    if defect.kind == "undefined_clause":
        message = f"Clause {defect.name} does not exist."
        return {"kind": defect.kind, "mark": defect.name, "fix": "", "message": message}
    word = defect.text.split(">", 1)[1].split()[0]
    message = f'This "{word}" has no condition before it at its own level.'
    return {"kind": defect.kind, "mark": word, "fix": "", "message": message}


def check_text(text: str) -> list[dict[str, Any]]:
    """Check text that someone typed or pasted. "row" is the line of the text, from 0."""
    clauses, rows = read_text(text)
    names = known_names(clauses)
    found = [
        {"row": rows[d.clause, d.line], "clause": d.clause, **explain(d, names)}
        for d in defects(clauses, names, chapter="")
    ]
    return sorted(found, key=lambda result: int(result["row"]))


def check_docx(file: Any) -> list[dict[str, Any]]:
    """Check a specification in Word format. "row" is the line inside the clause, from 0."""
    clauses = {clause.number: clause for clause in parse(docx.Document(file), "")}
    names = known_names(clauses)
    return [
        {"row": d.line, "clause": d.clause, **explain(d, names)} for d in defects(clauses, names)
    ]


# History: what happened to each defect in later versions of the same release?


@dataclass
class Fate:
    kind: str
    name: str
    clause: str
    first_seen: str
    last_seen: str
    removed_in: str = ""  # empty if the newest version of the release still has it
    how: str = ""
    seen_on: str = ""  # the days on which these versions were published
    removed_on: str = ""
    fix: str = ""  # the defined name that was probably meant


def release_branches() -> list[list[str]]:
    branches = defaultdict(list)
    for path in sorted((DATA / "interim").glob("clauses-*.jsonl")):
        code = path.stem.removeprefix("clauses-")
        branches[code[0]].append(code)
    return list(branches.values())


def follow(branch: list[str]) -> list[Fate]:
    open_now: dict[tuple[str, str], tuple[Fate, Defect]] = {}
    closed = []
    for code in branch:
        clauses = load(code)
        names = known_names(clauses)
        # One name used in five clauses is one defect. Every orphan "else" is its own.
        present = {(d.kind, d.name or d.text): d for d in reversed(defects(clauses, names))}
        for key in [key for key in open_now if key not in present]:
            fate, defect = open_now.pop(key)
            fate.removed_in = version_name(code)
            fate.how = how_removed(defect, clauses)
            fate.removed_on = published(code)
            closed.append(fate)
        for key, defect in present.items():
            if key not in open_now:
                version = version_name(code)
                fate = Fate(defect.kind, defect.name, defect.clause, version, version)
                fate.seen_on = published(code)
                fate.fix = explain(defect, names)["fix"]
                open_now[key] = (fate, defect)
            open_now[key][0].last_seen = version_name(code)
            open_now[key] = (open_now[key][0], defect)
    return closed + [fate for fate, _ in open_now.values()]


def how_removed(defect: Defect, clauses: Mapping[str, Clause]) -> str:
    clause = clauses.get(defect.clause)
    lines = [line.text for line in clause.lines] if clause else []
    if defect.text in lines:
        return "defined"  # the line is the same, so the missing definition was added
    return "reworded" if difflib.get_close_matches(defect.text, lines, 1, 0.7) else "deleted"


def history() -> list[Fate]:
    return [fate for branch in release_branches() for fate in follow(branch)]


def removed_by(changes: list[Change], found: list[Defect]) -> list[Defect]:
    """The defects whose wrong name or reference one of these changes takes out."""

    def has(text: str, name: str) -> bool:
        return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) is not None

    return [
        defect
        for defect in found
        if defect.name
        and any(
            change.clause == defect.clause
            and has(change.old, defect.name)
            and not has(change.new, defect.name)
            for change in changes
        )
    ]


def print_history(fates: list[Fate]) -> None:
    """Count each defect once, even if several releases had it. False alarms are left out."""
    by_defect = defaultdict(list)
    for fate in fates:
        by_defect[fate.kind, fate.name or fate.clause].append(fate)
    with LABELS.open() as handle:
        labels = list(csv.DictReader(handle))
    verdicts = {(r["kind"], r["name"] or r["clause"]): r["verdict"] for r in labels}
    print(f"{'check':<18}{'flagged':>8}{'real':>7}{'removed later':>15}{'still there':>13}")
    total = [0, 0, 0, 0]
    for kind in ("undefined_name", "undefined_clause", "orphan_else"):
        flagged = [key for key in by_defect if key[0] == kind]
        real = [key for key in flagged if verdicts.get(key) == "real"]
        removed = sum(any(fate.removed_in for fate in by_defect[key]) for key in real)
        row = [len(flagged), len(real), removed, len(real) - removed]
        total = [a + b for a, b in zip(total, row, strict=True)]
        print("{:<18}{:>8}{:>7}{:>15}{:>13}".format(kind, *row))
    print("{:<18}{:>8}{:>7}{:>15}{:>13}".format("all", *total))
    if unchecked := by_defect.keys() - verdicts.keys():
        print(f"not judged yet: {len(unchecked)}")
    same = sum(r["first"] == r["second"] for r in labels)
    print(f"judged twice, the second time blind: {same} of {len(labels)} verdicts agree")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("source", nargs="?", metavar="FILE or VERSION")
    parser.add_argument("--history", action="store_true")
    arguments = parser.parse_args()
    if arguments.history:
        fates = history()
        with RESULTS.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, list(Fate.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(vars(f) for f in sorted(fates, key=lambda f: (f.kind, f.name)))
        with VERSIONS.open("w", newline="") as handle:
            days = [
                (version_name(c), published(c)) for branch in release_branches() for c in branch
            ]
            csv.writer(handle).writerows([("version", "published"), *days])
        print_history(fates)
        print(f"{len(days)} versions, written to {RESULTS}")
        return
    if not arguments.source:
        parser.error("give a file or a version, or --history")
    path = Path(arguments.source)
    if path.suffix == ".docx":
        found = check_docx(str(path))
    elif path.is_file():
        found = check_text(path.read_text())
    elif re.fullmatch(r"\d+\.\d+\.\d+", arguments.source):
        from specradar.server import clauses_of  # it also downloads

        clauses = clauses_of(arguments.source)
        names = defined_names(clauses)
        found = [{"row": d.line, "clause": d.clause, **explain(d, names)} for d in defects(clauses)]
    else:
        parser.error(f"{arguments.source} is not a file and not a version such as 19.5.0")
    in_text = path.is_file() and path.suffix != ".docx"
    for result in found:
        place = f"{path}:{result['row'] + 1}" if in_text else f"clause {result['clause']}"
        print(f"{place}: {result['message']}")
    print(f"{len(found)} found" if found else "Nothing found that plain code can prove.")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
