"""
Part 6: write the clean data out, with enough provenance to defend it.

Three files come out of this part:

    clean_coffee.csv     the clean records, for humans and spreadsheets
    clean_coffee.jsonl   the same records, one JSON object per line, for machines
    rejects.csv          everything that did not make it, and why

The rejects file is the one people skip, and it is the one that matters. In six
months somebody will ask "why does this report say 1,338 coffees when the file
had 1,339?" Without a rejects file the honest answer is "I don't know."


PROVENANCE: SEVEN COLUMNS THAT MAKE THE DATA DEFENSIBLE
-------------------------------------------------------
Every clean row carries:

    run_id            which run produced this row
    source_file       which file it came from
    source_sha256     which *version* of that file
    source_line       which physical line - the number you fought for in Part 2
    row_index         its position among the data rows
    ingested_at       when the run happened
    pipeline_version  which version of your code

Given any single row, you can answer "where did this come from and what was done
to it" without re-running anything. That is the difference between data somebody
trusts and data somebody argues with.

`run_id` is a hash of the file's sha256 plus the pipeline version - not a
timestamp and not a counter. Same input, same code, same id. That means re-running
produces the same identifiers, so loading twice updates rows instead of
duplicating them.


ONE MORE COLUMN: analysis_ready
--------------------------------
`False` for the single row whose scores disagree with its total by 0.50. The row
is still written - the data is there, the disagreement is recorded, and anyone
computing an average can filter it out without having to know the story. You made
the judgement in Part 5; this column carries it to whoever uses the file.

Run `python -m pytest test_step6.py -q` until green.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from schema import SCORE_FIELDS, CoffeeRecord

PIPELINE_VERSION = "1.0.0"


@dataclass(frozen=True)
class RunInfo:
    """Facts about this run, stamped onto every row it produces."""
    source_file: str
    source_sha256: str
    ingested_at: dt.datetime
    pipeline_version: str = PIPELINE_VERSION

    @property
    def run_id(self) -> str:
        """A hash of the input and the code version - deliberately not a timestamp.

        Re-running unchanged inputs reproduces this id, which is what makes the
        load idempotent: the same rows carry the same identifiers instead of
        arriving twice with different ones.
        """
        seed = f"{self.source_sha256}{self.pipeline_version}"
        return hashlib.sha256(seed.encode()).hexdigest()[:12]


CLEAN_COLUMNS = [
    "run_id", "source_file", "source_sha256", "source_line", "row_index",
    "ingested_at", "pipeline_version",
    "species", "owner", "country_of_origin", "farm_name",
    "harvest_year", "grading_date", "bag_weight_kg", "number_of_bags", "altitude_m",
    *SCORE_FIELDS,
    "total_cup_points_stated", "total_cup_points_computed", "total_delta",
    "analysis_ready", "flags",
]

REJECT_COLUMNS = ["source_line", "row_index", "stage", "reason", "detail"]


# --------------------------------------------------------------------------

def is_analysis_ready(record: CoffeeRecord) -> bool:
    """False when the record carries the "total:disagrees_major" flag.

    One line. The judgement was made in Part 5; this just reads it.
    """
    return "total:disagrees_major" not in record.flags


def record_to_row(record: CoffeeRecord, run: RunInfo) -> dict:
    """Flatten one record into a dict of plain strings, in CLEAN_COLUMNS order.

    Steps:
      1. Build a dict with the values that come from `run` or need special
         handling:
             run_id, source_file, ingested_at (use .isoformat()),
             pipeline_version, source_sha256 and source_line and row_index
             (these three live on the record), analysis_ready, and
             flags -> "|".join(record.flags)

      2. For every remaining name in CLEAN_COLUMNS, read it off the record with
         getattr and convert:
             Decimal   -> format(value, "f")   NOT str(value), and never float()
             date       -> value.isoformat()
             None       -> ""
             otherwise  -> as-is

      3. Return the dict rebuilt in CLEAN_COLUMNS order:
             {name: row[name] for name in CLEAN_COLUMNS}

    Why `format(value, "f")`: it writes 60.000 as "60.000" and never as
    "6E+1". Decimal's str() can produce scientific notation, and a spreadsheet
    reading "6E+1" as text is a support ticket you do not want.
    """
    row = {
        "run_id": run.run_id,
        "source_file": run.source_file,
        "source_sha256": record.source_sha256,
        "source_line": record.source_line,
        "row_index": record.row_index,
        "ingested_at": run.ingested_at.isoformat(),
        "pipeline_version": run.pipeline_version,
        "analysis_ready": is_analysis_ready(record),
        "flags": "|".join(record.flags),
    }
    for name in CLEAN_COLUMNS:
        if name in row:
            continue
        value = getattr(record, name)
        if isinstance(value, Decimal):
            row[name] = format(value, "f")
        elif isinstance(value, dt.date):
            row[name] = value.isoformat()
        else:
            row[name] = "" if value is None else value
    return {name: row[name] for name in CLEAN_COLUMNS}


def write_clean_csv(records, run: RunInfo, path: Path) -> int:
    """Write the clean records to CSV. Return how many rows were written.

    Steps:
      1. path.parent.mkdir(parents=True, exist_ok=True)
      2. open(path, "w", newline="", encoding="utf-8")
         **newline="" is not optional on Windows.** Without it you get a blank
         line between every row, because csv writes \\r\\n and Windows then
         translates the \\n again.
      3. csv.DictWriter(handle, fieldnames=CLEAN_COLUMNS), writeheader(),
         then writerow(record_to_row(record, run)) for each record
      4. return len(records)
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CLEAN_COLUMNS)
        writer.writeheader()
        for record in records:
            writer.writerow(record_to_row(record, run))
    return len(records)


def write_clean_jsonl(records, run: RunInfo, path: Path) -> int:
    """Write one JSON object per line. Return how many were written.

    Same rows as the CSV, with one difference: put the real list back in the
    flags field (`row["flags"] = record.flags`) instead of the pipe-joined
    string. JSON has lists; CSV does not.

    Use json.dumps(row, ensure_ascii=False) so 林哲豪 stays readable rather than
    turning into \\u6797\\u54f2\\u8c6a, and write "\\n" after each line.

    Numbers stay strings here. A JSON parser would turn 90.58 into a float and
    reintroduce exactly the error you spent Part 1 learning to avoid.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for record in records:
            row = record_to_row(record, run)
            row["flags"] = record.flags
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(records)


def write_rejects_csv(failures, dropped, path: Path) -> int:
    """Write everything that did not make it into the clean file.

    `failures` is a list of (RawRecord, Built) pairs - rows that broke a schema
    rule. Built deliberately does not know where it came from; it is the result
    of a conversion, not a row. The caller holds both halves and pairs them,
    because a reject you cannot trace to a line number is not a report.

    `dropped` is the list of Dropped items from quality.deduplicate.

    Steps:
      1. rows = []
      2. for raw, built in failures: append
             {"source_line": raw.source_line, "row_index": raw.row_index,
              "stage": "validation", "reason": built.error.split(":")[0],
              "detail": built.error}
      3. for item in dropped: append
             {"source_line": item.record.source_line,
              "row_index": item.record.row_index,
              "stage": "deduplication", "reason": item.reason,
              "detail": f"duplicate of the row at line {item.kept_source_line}"}
      4. sort rows by source_line, write with csv.DictWriter and REJECT_COLUMNS
         (again with newline=""), return len(rows)

    Splitting `reason` from `detail` is deliberate: `reason` is countable for the
    Part 7 report, `detail` is readable for the person investigating.
    """
    rows = []
    for raw, built in failures:
        rows.append({"source_line": raw.source_line,
                     "row_index": raw.row_index,
                     "stage": "validation", "reason": built.error.split(":")[0],
                     "detail": built.error})
    for item in dropped:
        rows.append({"source_line": item.record.source_line,
                     "row_index": item.record.row_index,
                     "stage": "deduplication", "reason": item.reason,
                     "detail": f"duplicate of the row at line {item.kept_source_line}"})
    rows.sort(key=lambda r: r["source_line"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REJECT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)
