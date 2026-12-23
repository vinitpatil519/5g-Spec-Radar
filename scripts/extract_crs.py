"""Extract one spec's rows from the 3GPP change request database into a CSV (takes seconds)."""

import csv
import io
import sys
import zipfile
from pathlib import Path

from python_calamine import CalamineWorkbook

spec = sys.argv[1] if len(sys.argv) > 1 else "38.331"
archive = zipfile.ZipFile("data/raw/crdb.zip")
workbook = CalamineWorkbook.from_filelike(io.BytesIO(archive.read(archive.namelist()[0])))
rows = workbook.get_sheet_by_index(0).iter_rows()
header = next(rows)
assert header[0] == "Spec number", f"unexpected header: {header}"
matches = [row for row in rows if str(row[0]) == spec]
assert matches, f"no change requests found for {spec}"

out = Path(f"data/interim/crs_{spec.replace('.', '')}.csv")
with out.open("w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(header)
    writer.writerows(matches)
print(f"{len(matches)} change requests written to {out}")
