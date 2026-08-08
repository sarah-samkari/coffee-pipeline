"""
Part 2: load the file properly, and remember where every row came from.

Part 1 answered "what is in this file?". Part 2 builds the loader the rest of the
pipeline will actually use. One new idea: **provenance**.

When your report says "row 1229 was rejected", someone has to open the CSV and
find it. That is harder than it sounds here, because three rows in this file
contain line breaks *inside* a value. The file has 1,347 physical lines but only
1,339 data rows. Counting rows as you go gives you the wrong number, and points
your colleague at the wrong line.

`csv.reader` tracks the true physical line for you in `reader.line_num`. Use it.

Run `python -m pytest test_step2.py -q` until it is green.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Reuse what you already wrote and tested in Part 1. Never write the same
# function twice - if it needed fixing, you would have to remember both copies.
from explore import detect_delimiter, detect_encoding, sha256_of

DATA = Path(__file__).parent / "data" / "raw" / "coffee_ratings.csv"


@dataclass(frozen=True)
class SourceFile:
    """Everything needed to prove which file, and which version of it, was read."""
    path: str
    sha256: str
    encoding: str
    delimiter: str
    loaded_at: datetime


@dataclass(frozen=True)
class RawRecord:
    """One row, still entirely strings, tagged with where it came from."""
    source_line: int      # last physical line of this row in the file (1-based)
    row_index: int        # position among data rows (0-based), header excluded
    values: dict[str, str]


@dataclass
class RawTable:
    source: SourceFile
    header: list[str]
    records: list[RawRecord]


# --------------------------------------------------------------------------

def load(path: Path = DATA) -> RawTable:
    """Read `path` into a RawTable.

    Steps:
      1. read the bytes, detect the encoding, decode  (your Part 1 functions)
      2. detect the delimiter                         (your Part 1 function)
      3. feed the text to csv.DictReader
      4. for each row, build a RawRecord with:
           - source_line = reader.line_num   <- the physical line, not a counter
           - row_index   = its position, counting from 0
           - values      = dict(row)
      5. build a SourceFile with the path, sha256, encoding, delimiter, and
         datetime.now(timezone.utc) as loaded_at
      6. return RawTable(source, header, records)

    Hint for step 4: `for row_index, row in enumerate(reader):` gives you the
    counter, and `reader.line_num` gives you the truth. They are not the same
    number, and that difference is the whole point of this step.

    Every value stays a string. No cleaning here - that is Part 3.
    """
    raw = Path(path).read_bytes()
    encoding = detect_encoding(raw)
    text = raw.decode(encoding)
    delimiter = detect_delimiter(text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    records = []
    for row_index, row in enumerate(reader):
        records.append(RawRecord(source_line=reader.line_num,
                                 row_index=row_index,
                                 values=dict(row)))
    source = SourceFile(path=str(path), sha256=sha256_of(path), encoding=encoding,
                        delimiter=delimiter, loaded_at=datetime.now(timezone.utc))
    return RawTable(source=source, header=list(reader.fieldnames), records=records)


def find_by_line(table: RawTable, line: int) -> RawRecord | None:
    """Return the record whose source_line is `line`, or None.

    This is the affordance that makes your reject report usable: someone reads
    "rejected: line 922", runs this, and sees exactly what was on that line.
    """
    for record in table.records:
        if record.source_line == line:
            return record
    return None


def main() -> None:
    """Print a short load summary.

    Suggested: the file name, sha256, encoding, delimiter, how many records were
    loaded, the physical line the last record ends on, and the three records
    whose values contain a line break (look for "\\n" inside record.values).

    That last bit is worth printing once, so you can see with your own eyes why
    row numbers and line numbers had to be tracked separately.
    """
    table = load()
    src = table.source
    print(f"file        : {Path(src.path).name}")
    print(f"sha256      : {src.sha256}")
    print(f"encoding    : {src.encoding}   delimiter: {src.delimiter!r}")
    print(f"loaded at   : {src.loaded_at:%Y-%m-%d %H:%M:%S} UTC")
    print(f"records     : {len(table.records)} rows x {len(table.header)} columns")
    print(f"last record : row_index {table.records[-1].row_index}, "
          f"physical line {table.records[-1].source_line}")

    print("\n-- records containing a line break inside a value --")
    for rec in table.records:
        broken = [c for c, v in rec.values.items() if v and "\n" in v]
        if broken:
            print(f"  row_index {rec.row_index:4}  ends on line {rec.source_line:5}  "
                  f"columns: {', '.join(broken)}")
            sample = rec.values[broken[0]].replace("\n", "\\n")
            print(f"      {broken[0]} = {sample[:60]!r}")


if __name__ == "__main__":
    main()
