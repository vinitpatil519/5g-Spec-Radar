"""Check parsed change requests against sources that the parser never used.

1. Cover sheets: title, category, release and version on 20 random cover sheets, against the
   change request database, which 3GPP keeps separately.
2. Changes: a change request says "replace this text by that text" in one clause. If we parsed it
   correctly, the old text is in the version it starts from, in that clause.
3. Leak guard: a run on the version a correction starts from must not be able to see it.
"""

import io
import random
import re
import zipfile
from collections import Counter, defaultdict

import docx
from docx.oxml.ns import qn

from specradar import crs
from specradar.crs import squash
from specradar.spec import clauses_path, load, published, version_code


def plain(text: str) -> str:
    return "".join(re.sub(r"[\W_]", "", squash(text).lower()).split())


requests = crs.load()
rows = {row["CR number"]: row for row in crs.wanted()}

print("1. Cover sheets against the database")
random.seed(0)
wrong = 0
for request in random.sample(requests, 20):
    _, path = crs.source(rows[request.number])
    with zipfile.ZipFile(path) as archive:
        for name in (n for n in archive.namelist() if n.lower().endswith(".docx")):
            document = docx.Document(io.BytesIO(archive.read(name)))
            cover, end = crs.read_cover(document)
            if cover.get("number", "").lstrip("0") == request.number.lstrip("0"):
                break
    tables = [b for b in list(document.element.body)[:end] if b.tag == qn("w:tbl")]
    printed = plain(" ".join(" ".join(row) for table in tables for row in crs.cover_rows(table)))
    expected = {
        "title": request.title,
        "category": f"Category:{request.category}",
        "release": f"Release:{request.release}",
        "version": f"Current version:{request.version_from}",
        "reason": request.reason[:200],
    }
    missing = [name for name, value in expected.items() if plain(value) not in printed]
    wrong += bool(missing)
    note = f"NOT ON THE COVER: {', '.join(missing)}" if missing else "ok"
    print(f"   CR {request.number}  {len(request.changes):>3} changes  {note}")
print(f"   {20 - wrong} of 20 agree in every field\n")

print("2. Old text against the version it starts from")
groups = defaultdict(list)
for request in requests:
    if clauses_path(version_code(request.version_from)).exists():
        groups[request.version_from].append(request)
counts: dict[bool, Counter[str]] = {True: Counter(), False: Counter()}
for version, group in sorted(groups.items()):
    pages = {number: plain(c.heading + c.text) for number, c in load(version_code(version)).items()}
    for request in group:
        count = counts[request.date > crs.MODEL_CUTOFF]
        count["requests"] += 1
        for change in request.changes:
            old = plain(change.old)
            if len(old) < 15:
                continue
            count["changes"] += 1
            number = crs.resolve(change.clause, pages)
            count["right clause"] += bool(number and old in pages[number])
            count["in the version"] += any(old in page for page in pages.values())
for recent, count in counts.items():
    name = "Final test" if recent else "Others"
    print(
        f"   {name:<11}{count['requests']:>4} change requests, {count['changes']:>5} changes: "
        f"{count['right clause'] / count['changes']:.1%} in the named clause, "
        f"{count['in the version'] / count['changes']:.1%} somewhere in the version"
    )

print("\n3. Leak guard on real data")
visible = [
    request.number
    for version, group in groups.items()
    for request in group
    if request.date <= published(version_code(version))
]
total = sum(len(group) for group in groups.values())
print(f"   {len(visible)} of {total} corrections are visible to a run on the version they fix")
