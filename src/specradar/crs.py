"""Download 3GPP change requests and split each edit into the text before and after it.

Usage: python -m specradar.crs            # everything in scope, cached
       python -m specradar.crs 5922 5899  # only these CR numbers
"""

import csv
import io
import json
import re
import sys
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import docx
from docx.oxml.ns import qn

from specradar.download import FTP, NotFound, SourceUnavailable, fetch, tdoc_url
from specradar.spec import (
    DATA,
    NUMBER,
    heading_level,
    paragraph_text,
    split_heading,
    style_names,
    style_of,
)

# Everything dated after this day is unseen by the main model (claude-haiku-5-5, June 2026).
MODEL_CUTOFF = "2026-06-30"
SCOPE_WORDS = re.compile(
    r"handover|re-?establish|reconfiguration with sync|radio link failure"
    r"|\b(DAPS|CHO|LTM|CPAC?|RLF|T301|T304|T310|T311)\b|conditional reconf",
    re.IGNORECASE,
)
CHANGE_REQUESTS = DATA / "interim/change-requests.jsonl"
FAILURES = DATA / "interim/change-request-failures.csv"


@dataclass(frozen=True)
class Change:
    clause: str  # as printed in the CR: a clause number, or the name of an unnumbered heading
    old: str  # empty when the paragraph is new
    new: str  # empty when the paragraph was removed


@dataclass
class ChangeRequest:
    number: str
    revision: str
    title: str
    category: str
    release: str
    version_from: str
    version_to: str
    date: str
    meeting: str
    tdoc: str
    reason: str = ""
    summary: str = ""
    consequences: str = ""
    clauses_affected: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)


class BadChangeRequest(Exception):
    """The file was downloaded but does not hold the expected change request."""


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def cover_rows(table: Any) -> list[list[str]]:
    return [
        [squash(" ".join(paragraph_text(p) for p in cell.iter(qn("w:p")))) for cell in row]
        for row in ([*r.iterfind(qn("w:tc"))] for r in table.iterfind(qn("w:tr")))
    ]


def read_cover(document: Any) -> tuple[dict[str, str], int]:
    """Cover sheet fields, and the position of the first block after the cover."""
    labels = {
        "reason for change": "reason",
        "summary of change": "summary",
        "consequences if": "consequences",
        "clauses affected": "clauses",
    }
    fields: dict[str, str] = {}
    end = 0
    for position, block in enumerate(document.element.body):
        if block.tag != qn("w:tbl"):
            continue
        for row in cover_rows(block):
            joined = " ".join(row)
            if "number" not in fields and (found := re.search(r"\bCR\s+(\d{3,5})\b", joined)):
                fields["number"] = found[1]
            for label, name in labels.items():
                if name not in fields and row[0].lower().startswith(label):
                    fields[name] = squash(" ".join(row[1:]))
                    end = position + 1
        if "clauses" in fields:
            break
    return fields, end


def split_clauses(text: str) -> list[str]:
    """'5.3.5.1, 5.3.7.2 and 6.3.2' as a list. Names of messages or fields are left out."""
    return re.findall(rf"(?<![\w.])(?:{NUMBER}|[A-Z]\.{NUMBER}|[A-Z]\.\d+)(?!\w)", text)


def read_changes(document: Any, start: int) -> list[Change]:
    names = style_names(document)
    changes: list[Change] = []
    clause, parent = "", None
    for block in list(document.element.body)[start:]:
        for paragraph in block.iter(qn("w:p")) if block.tag == qn("w:tbl") else [block]:
            if paragraph.tag != qn("w:p"):
                continue
            style = style_of(paragraph, names)
            old, new = (
                squash(paragraph_text(paragraph, "old")),
                squash(paragraph_text(paragraph, "new")),
            )
            if heading_level(style) and (new or old):
                number, title = split_heading(new or old, None)
                if number[0].isdigit() or re.match(r"(Annex )?[A-Z](\.|$)", number):
                    clause = parent = number
                else:
                    clause = f"{parent}/{title}" if parent else title
            if old != new:
                changes.append(Change(clause, old, new))
    return changes


def database_rows() -> list[dict[str, str]]:
    with (DATA / "interim/crs_38331.csv").open(newline="") as handle:
        return list(csv.DictReader(handle))


def approved_corrections() -> list[dict[str, str]]:
    return [
        row
        for row in database_rows()
        if row["TSG-level status"] == "approved" and row["Category"] == "F"
    ]


def wanted() -> list[dict[str, str]]:
    """Corrections in scope from any year, and every correction since 2025."""
    return [
        row
        for row in approved_corrections()
        if row["Date"] >= "2025" or SCOPE_WORDS.search(row["Subject"])
    ]


def source(row: dict[str, str]) -> tuple[str, Path]:
    tdoc = row["WG Tdoc"]
    if tdoc != "-":
        url = tdoc_url(row["Meeting WG-level"], tdoc)
    else:  # approved directly by the plenary
        tdoc = row["TSG Tdoc"]
        plenary = row["Meeting TSG-level"].removeprefix("3GPPRAN#")
        url = f"{FTP}/tsg_ran/TSG_RAN/TSGR_{plenary}/Docs/{tdoc}.zip"
    return url, DATA / f"raw/crs/{tdoc}.zip"


def read(row: dict[str, str], content: bytes) -> ChangeRequest:
    """Parse the zip of one change request and check that it is the one the database names."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        documents = [n for n in archive.namelist() if n.lower().endswith(".docx")]
        if not documents:
            kinds = sorted({Path(n).suffix for n in archive.namelist()})
            raise BadChangeRequest(f"no .docx in the zip, only {kinds}")
        found = []
        for name in documents:
            document = docx.Document(io.BytesIO(archive.read(name)))
            cover, start = read_cover(document)
            found.append(cover.get("number", "none").lstrip("0"))
            if found[-1] == row["CR number"].lstrip("0"):
                break
        else:
            raise BadChangeRequest(f"cover sheets name CR {found}, expected {row['CR number']}")
    request = ChangeRequest(
        number=row["CR number"],
        revision=row["Revision"].replace("-", "0"),
        title=row["Subject"],
        category=row["Category"],
        release=row["Release"],
        version_from=row["Version-current"],
        version_to=row["Version-new"],
        date=row["Date"],
        meeting=row["Meeting WG-level"],
        tdoc=row["WG Tdoc"],
        reason=cover.get("reason", ""),
        summary=cover.get("summary", ""),
        consequences=cover.get("consequences", ""),
        clauses_affected=split_clauses(cover.get("clauses", "")),
        changes=read_changes(document, start),
    )
    if not request.reason:
        raise BadChangeRequest("the cover sheet has no reason for change")
    if not request.changes:
        raise BadChangeRequest("no tracked changes found")
    return request


@lru_cache(maxsize=1)
def load() -> list[ChangeRequest]:
    requests = []
    with CHANGE_REQUESTS.open() as handle:
        for row in map(json.loads, handle):
            row["changes"] = [Change(**change) for change in row["changes"]]
            requests.append(ChangeRequest(**row))
    return requests


def main() -> None:
    numbers = set(sys.argv[1:])
    rows = [r for r in wanted() if not numbers or r["CR number"] in numbers]
    requests, failures = [], []
    for row in rows:
        try:
            url, path = source(row)
            requests.append(read(row, fetch(url, path).read_bytes()))
        except (NotFound, SourceUnavailable, BadChangeRequest, ValueError, KeyError) as error:
            failures.append((row["CR number"], type(error).__name__, str(error)))
        except zipfile.BadZipFile as error:
            failures.append((row["CR number"], "BadZipFile", str(error)))
    print(f"{len(rows)} change requests wanted, {len(requests)} read, {len(failures)} failed")
    for kind, count in Counter(kind for _, kind, _ in failures).most_common():
        print(f"  {kind}: {count}")
    if numbers:
        for request in requests:
            print(json.dumps(asdict(request), indent=1, ensure_ascii=False))
        return
    with CHANGE_REQUESTS.open("w") as handle:
        handle.writelines(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in requests)
    with FAILURES.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["cr", "kind", "detail"])
        writer.writerows(failures)
    print(f"written to {CHANGE_REQUESTS}; failures listed in {FAILURES}")


if __name__ == "__main__":
    main()
