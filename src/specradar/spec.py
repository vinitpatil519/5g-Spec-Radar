"""Read a 3GPP specification (.docx) into clauses without losing the nesting of its conditions.

Usage: python -m specradar.spec j00 j40 j50
"""

import csv
import gc
import io
import json
import os
import re
import sys
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import docx
from docx.oxml.ns import qn

DATA = Path(os.environ.get("SPECRADAR_DATA", "data"))
Side = Literal["old", "new"]
Kind = Literal["text", "rule", "note", "asn1", "table"]

_MARKER = re.compile(r"\s*(\d+)>\s*")
_PART = r"\d+(?:[a-z]+\d*)?"  # one step of a clause number: "13", "12a" or "13b1"
NUMBER = rf"{_PART}(?:\.{_PART})+"
_NUMBERED = re.compile(rf"({_PART}(?:\.{_PART})*|[A-Z](?:\.{_PART})+)\s+(\S.*)", re.DOTALL)
_LOST_HEADING = re.compile(rf"(?:({NUMBER}|[A-Z](?:\.{_PART})+)\t\S.*|–\t\S+)")
_VERSION_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


@dataclass(frozen=True)
class Line:
    kind: Kind
    depth: int  # 0 for plain text; 1 to 9 for the "1>" to "9>" nesting levels
    text: str


@dataclass
class Clause:
    number: str  # "5.3.5.8.3", or "6.2.2/RRCReconfiguration" for an unnumbered heading
    title: str
    parent: str | None
    version: str
    heading: str  # as printed
    lines: list[Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        """The clause body, one line per paragraph, indented by nesting depth."""
        return "\n".join("  " * line.depth + line.text for line in self.lines)


def version_name(code: str) -> str:
    """'j50' is 19.5.0: one base-36 digit per part."""
    return ".".join(str(_VERSION_DIGITS.index(char)) for char in code)


def version_code(name: str) -> str:
    return "".join(_VERSION_DIGITS[int(part)] for part in name.split("."))


def paragraph_text(paragraph: Any, side: Side = "new") -> str:
    """Paragraph text before ("old") or after ("new") the tracked changes in it."""
    skipped = {qn("w:ins"), qn("w:moveTo")} if side == "old" else {qn("w:del"), qn("w:moveFrom")}
    nested = {qn("w:p"), qn("w:pPr"), qn("w:rPr")}
    parts: list[str] = []

    def walk(node: Any) -> None:
        for child in node:
            tag = child.tag
            if tag in skipped or tag in nested:
                continue
            if tag in (qn("w:t"), qn("w:delText")):
                parts.append(child.text or "")
            elif tag == qn("w:tab"):
                parts.append("\t")
            elif tag in (qn("w:br"), qn("w:cr")):
                parts.append("\n")
            elif tag == qn("w:noBreakHyphen"):
                parts.append("-")
            else:
                walk(child)

    walk(paragraph)
    return "".join(parts).replace("\xa0", " ")


def style_names(document: Any) -> dict[str | None, str]:
    names = {style.style_id: style.name for style in document.styles}
    names[None] = "Normal"
    return names


def style_of(paragraph: Any, names: dict[str | None, str]) -> str:
    found = paragraph.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    return names.get(None if found is None else found.get(qn("w:val")), "Normal")


def heading_level(style: str, text: str) -> int | None:
    """Level of a heading, or None. 0 means: a heading without a number that lost its style."""
    if match := re.fullmatch(r"(?:Heading |H)(\d)", style):
        return int(match[1])
    # Older versions print some headings in the style "Normal". Word then leaves them out of the
    # contents too, so only the form "5.8.13<tab>Title" still shows what they are.
    if style == "Normal" and (match := _LOST_HEADING.fullmatch(text.strip())):
        return match[1].count(".") + 1 if match[1] else 0
    return None


def make_line(style: str, text: str) -> Line | None:
    """The printed "2>" marker wins over the Word style: it is what a reader of the spec sees."""
    if not text.strip():
        return None
    if style == "PL" or style.startswith("Style PL"):
        return Line("asn1", 0, text.rstrip())
    indent = re.fullmatch(r"B(\d)", style)
    marker = _MARKER.match(text)
    clean = re.sub(r"\s+", " ", text).strip()
    if marker or indent:
        depth = int(marker[1]) if marker else int(indent[1])  # type: ignore[index]
        return Line("rule", depth, clean)
    is_note = style in ("NO", "Editor's Note") or clean.startswith("NOTE")
    return Line("note" if is_note else "text", 0, clean)


def table_lines(table: Any, side: Side = "new") -> Iterator[Line]:
    for row in table.iter(qn("w:tr")):
        cells = []
        for cell in row.findall(qn("w:tc")):
            texts = (paragraph_text(p, side) for p in cell.iter(qn("w:p")))
            cells.append(re.sub(r"\s+", " ", " ".join(texts)).strip())
        if any(cells):
            yield Line("table", 0, " | ".join(cells))


def parse(document: Any, version: str) -> list[Clause]:
    names = style_names(document)
    seen: dict[str, int] = {}
    clauses: list[Clause] = []
    open_clauses: list[tuple[int, Clause]] = []  # the current clause and its ancestors
    for block in document.element.body:
        if block.tag == qn("w:tbl"):
            if clauses:
                clauses[-1].lines.extend(table_lines(block))
            continue
        if block.tag != qn("w:p"):
            continue
        style, text = style_of(block, names), paragraph_text(block)
        level = heading_level(style, text)
        if level is None or not text.strip():
            line = make_line(style, text)
            if line and clauses:  # text before the first heading is the cover and the contents
                clauses[-1].lines.append(line)
            continue
        # Annexes use "Heading 8" but sit at the top level.
        level = 1 if text.startswith("Annex") else level
        if level == 0:  # same level as the unnumbered heading before it, or one below its parent
            above, clause = open_clauses[-1]
            level = above if "/" in clause.number else above + 1
        while open_clauses and open_clauses[-1][0] >= level:
            open_clauses.pop()
        parent = open_clauses[-1][1].number if open_clauses else None
        number, title = split_heading(text, parent)
        # 19.0.0 really prints two different clauses 5.5a. Keep both instead of dropping one.
        seen[number] = seen.get(number, 0) + 1
        if seen[number] > 1:
            number = f"{number} ({seen[number]})"
        clause = Clause(number, title, parent, version, re.sub(r"\s+", " ", text).strip())
        clauses.append(clause)
        open_clauses.append((level, clause))
    return clauses


def read_text(text: str) -> tuple[dict[str, Clause], dict[tuple[str, int], int]]:
    """Read plain text: "5.1.2 Title" headings, "1>" rules and "Name ::=" definitions.

    Also returns the row of each clause line, so that a result can be marked in the text.
    """
    clause = Clause("", "", None, "", "")
    clauses, rows, in_definition = {"": clause}, {}, False
    for row, printed in enumerate(text.splitlines()):
        clean = re.sub(r"\s+", " ", printed).strip()
        if not in_definition and re.fullmatch(rf"{NUMBER} [^\W\d_].*[^;:.,]", clean):
            number, title = clean.split(" ", 1)
            clause = clauses[number] = Clause(number, title, None, "", clean)
            continue
        in_definition = "::=" in clean or (in_definition and bool(clean))
        if line := make_line("PL" if in_definition else "", printed):
            rows[clause.number, len(clause.lines)] = row
            clause.lines.append(line)
    return clauses, rows


def split_heading(text: str, parent: str | None) -> tuple[str, str]:
    text = re.sub(r"\s+", " ", text).strip()
    if annex := re.match(r"(Annex [A-Z])\b.*?: ?(.*)", text):
        return annex[1], annex[2]
    if numbered := _NUMBERED.fullmatch(text):
        return numbered[1], numbered[2]
    name = text.lstrip("–-— ")
    return f"{parent}/{name}" if parent else name, name


def contents_entries(document: Any) -> set[str]:
    """Headings in the document's own table of contents. Only for checking: parse() ignores them."""
    names = style_names(document)
    return {
        re.sub(r"\s+", " ", paragraph_text(paragraph).rsplit("\t", 1)[0]).strip()
        for paragraph in document.element.body.iterfind(qn("w:p"))
        if style_of(paragraph, names).lower().startswith("toc ")
    }


def open_docx(code: str) -> tuple[Any, str]:
    """The Word document of one version, and the day it was published (its date in the zip)."""
    with zipfile.ZipFile(DATA / f"raw/38331-{code}.zip") as archive:
        entry = next(i for i in archive.infolist() if i.filename.endswith(".docx"))
        year, month, day = entry.date_time[:3]
        published_on = f"{year}-{month:02}-{day:02}"
        # The leak guard trusts this date, so a missing one (zip writes 1980) must stop us.
        if published_on < last_correction(code):
            raise ValueError(f"{code}: zip date {published_on} is before the version could exist")
        return docx.Document(io.BytesIO(archive.read(entry))), published_on


def last_correction(code: str) -> str:
    """Day of the newest approved change in a version. The version cannot be older than this."""
    changes = DATA / "interim/crs_38331.csv"
    if not changes.exists():  # without the list of changes there is nothing to compare with
        return "2017-12-01"
    with changes.open(newline="") as handle:
        days = [
            row["Date"]
            for row in csv.DictReader(handle)
            if row["Version-new"] == version_name(code) and row["TSG-level status"] == "approved"
        ]
    return max(days, default="2017-12-01")  # before the first draft of TS 38.331 was approved


def clauses_path(code: str) -> Path:
    return DATA / f"interim/clauses-{code}.jsonl"


@lru_cache(maxsize=4)
def load(code: str) -> dict[str, Clause]:
    """Parsed clauses of one version by number. Raises FileNotFoundError if it was never parsed."""
    clauses = {}
    with clauses_path(code).open() as handle:
        for row in map(json.loads, handle):
            row["lines"] = [Line(**line) for line in row["lines"]]
            clauses[row["number"]] = Clause(**row)
    return clauses


def published(code: str) -> str:
    """Publication day of a parsed version. Raises KeyError if it was never parsed."""
    return str(json.loads((DATA / "interim/versions.json").read_text())[code])


def parse_version(code: str) -> tuple[list[Clause], Any]:
    """Parse one downloaded version and save its clauses and publication day."""
    document, day = open_docx(code)
    clauses = parse(document, version_name(code))
    dates = DATA / "interim/versions.json"
    dates.parent.mkdir(parents=True, exist_ok=True)
    known = json.loads(dates.read_text()) if dates.exists() else {}
    dates.write_text(json.dumps(known | {code: day}, indent=1, sort_keys=True))
    with clauses_path(code).open("w") as handle:
        handle.writelines(json.dumps(asdict(c), ensure_ascii=False) + "\n" for c in clauses)
    return clauses, document


def main() -> None:
    for code in sys.argv[1:]:
        clauses, document = parse_version(code)
        print(f"{version_name(code)}: {len(clauses)} clauses, published {published(code)}")
        print(
            f"  repeated numbers in the source: {[c.number for c in clauses if '(2)' in c.number]}"
        )
        listed = contents_entries(document)
        missing = sorted(listed - {c.heading for c in clauses})
        print(f"  contents entries: {len(listed)}, not found among clauses: {missing or 'none'}")
        del document
        gc.collect()  # a Word document is a reference cycle of over 100 MB


if __name__ == "__main__":
    main()
