"""Compare parsed clauses with LibreOffice's own text export of the same Word file.

LibreOffice shares no code with our parser, so agreement is real evidence.
Make the export first (about 2 minutes):
    soffice --headless --convert-to txt:Text --outdir data/interim/check 38331-j00.docx
Then: python scripts/check_parser.py j00
"""

import random
import re
import sys

from specradar.spec import DATA, Line, load

SCOPE = ("5.3.5", "5.3.7")


def squash(text: str) -> str:
    # Our parser turns the non-breaking hyphen into a plain one on purpose.
    return re.sub(r"\s+", " ", text.replace("\u2011", "-")).strip()


code = sys.argv[1]
export = [squash(line) for line in (DATA / f"interim/check/38331-{code}.txt").open()]
export = [line for line in export if line]
clauses = load(code)
places: list[tuple[str, Line]] = []
total = wrong = 0
for number, clause in clauses.items():
    if not number.startswith(SCOPE) or re.match(r"5\.3\.[57]\d", number):
        continue
    # The heading appears twice: in the contents (with a page number) and in the body.
    start = export.index(squash(clause.heading)) + 1
    lines = [line for line in clause.lines if line.kind != "table"]
    for offset, line in enumerate(lines):
        total += 1
        shown = export[start + offset]
        marker = re.match(r"(\d+)>", shown)
        depth_ok = marker is None or int(marker[1]) == line.depth
        if shown != squash(line.text) or not depth_ok:
            wrong += 1
            print(f"DIFFERENT in {number} line {offset + 1}")
        places.append((number, line))
print(f"clauses {' and '.join(SCOPE)}: {total} lines compared in order, {wrong} different")

random.seed(0)
deep = [p for p in places if p[1].depth >= 5]
print("\n10 places to check by hand in Word:")
for number, line in random.sample(deep, 5) + random.sample(places, 5):
    print(f"  {number:<16} depth {line.depth}  {line.text[:70]}")
