"""Check parsed change requests against the specification versions they start from and lead to.

A change request says "replace this text by that text" in one clause. If we parsed it correctly,
the old text is in the version it starts from and the new text is in the version it leads to.
Nothing in the parser knows this, so agreement is real evidence.
"""

import random
from collections import Counter, defaultdict

from specradar import crs
from specradar.crs import squash
from specradar.spec import clauses_path, load, version_code


def plain(text: str) -> str:
    return "".join(squash(text).lower().split())


def pages(version: str) -> dict[str, str]:
    return {number: plain(clause.text) for number, clause in load(version_code(version)).items()}


by_version = defaultdict(list)
for request in crs.load():
    versions = (request.version_from, request.version_to)
    if all(clauses_path(version_code(v)).exists() for v in versions):
        by_version[versions].append(request)

counts: Counter[str] = Counter()
unplaced = []
for (old_version, new_version), requests in sorted(by_version.items()):
    before, after = pages(old_version), pages(new_version)
    for request in requests:
        counts["change requests"] += 1
        for change in request.changes:
            for name, text, clauses in (("old", change.old, before), ("new", change.new, after)):
                if len(plain(text)) < 15:
                    continue
                counts[f"{name} text"] += 1
                number = crs.resolve(change.clause, clauses)
                if number and plain(text) in clauses[number]:
                    counts[f"{name} text in the named clause"] += 1
                elif any(plain(text) in page for page in clauses.values()):
                    counts[f"{name} text in another clause"] += 1
                elif name == "old":
                    unplaced.append((request.number, change.clause, text[:80]))

for name in sorted(counts):
    print(f"{name:<34}{counts[name]:>6}")
for name in ("old", "new"):
    share = counts[f"{name} text in the named clause"] / counts[f"{name} text"]
    print(f"{name} text found where the change request says: {share:.1%}")
random.seed(0)
print("\nOld text that was not found (10 random examples):")
for number, clause, text in random.sample(unplaced, min(10, len(unplaced))):
    print(f"  CR {number} {clause}: {text}")
