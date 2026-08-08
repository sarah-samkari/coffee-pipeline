"""
Step 1: profile the raw file before changing a single value.

Fill in every function marked TODO until `python -m pytest test_step1.py -q`
is green, then run `python explore.py` to print your profile.

Two rules for this step:

1. **Everything stays a string.** Do not use pandas here, and do not convert
   types yet. The moment you let a library guess types, it hides the mess you
   are trying to find - `pd.read_csv` will silently turn "NA" into NaN, "1 kg"
   into a string column, and "190164" into a plausible-looking altitude.
2. **Never edit the raw file.** It is the evidence. Everything you learn goes in
   your profile output, not into the input.
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATA = Path(__file__).parent / "data" / "raw" / "coffee_ratings.csv"

# Values that mean "missing". This file mostly uses the literal string "NA",
# which no amount of squinting at a blank-cell count will reveal.
NULL_SENTINELS = {"", "na", "n/a", "n.a.", "null", "none", "nan", "unknown", "?", "-"}

# The reconciliation rule: these ten scores should sum to TOTAL_COLUMN.
COMPONENT_SCORES = ["aroma", "flavor", "aftertaste", "acidity", "body", "balance",
                    "uniformity", "clean_cup", "sweetness", "cupper_points"]
TOTAL_COLUMN = "total_cup_points"

# There is no id column, so a "same thing twice" check needs a business key.
# Note the trap: lot_number is missing on 1,064 of 1,339 rows, so this key is
# partly built from nulls. Think about whether that is safe before trusting it.
DEDUPE_KEY = ("owner", "farm_name", "lot_number", "harvest_year", "total_cup_points")


@dataclass
class Table:
    """A raw table, still entirely made of strings."""
    rows: list[dict[str, str]]
    header: list[str]
    encoding: str
    delimiter: str
    sha256: str
    path: str


# --------------------------------------------------------------------------
# 1. pin the input
# --------------------------------------------------------------------------

def sha256_of(path: Path) -> str:
    """Return the hex sha256 of the file's bytes.

    Why: every number you report is only true of one exact version of the input.
    Record this digest in your outputs and "which file produced this?" stops
    being an argument.
    """
    file_bytes = Path(path).read_bytes()
    return hashlib.sha256(file_bytes).hexdigest()


# --------------------------------------------------------------------------
# 2. detect encoding and delimiter (do not assume)
# --------------------------------------------------------------------------

def detect_encoding(raw: bytes, candidates: tuple[str, ...] = ("utf-8", "cp1252", "latin-1")) -> str:
    """Return the first candidate encoding that decodes `raw` without error.

    Try each in order, strictly. Order matters: latin-1 decodes *any* byte
    sequence without raising, so it must come last or it will win every time and
    quietly mangle real UTF-8 text.

    Raise ValueError if nothing decodes.
    """
    for enc in candidates:
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    raise ValueError("no candidate encoding decoded this file")


def detect_delimiter(text: str) -> str:
    """Guess the delimiter from ',', ';', '\\t', '|'.

    Count occurrences in the first ~50 lines and take the winner. Sampling the
    head rather than the whole file keeps this fast on large exports.
    """
    head = "\n".join(text.split("\n")[:50])
    counts = {d: head.count(d) for d in (",", ";", "\t", "|")}
    return max(counts, key=counts.get)


def read_table(path: Path) -> Table:
    """Read the file into a Table of raw strings.

    Steps: read bytes -> detect encoding -> decode -> detect delimiter ->
    csv.DictReader -> collect rows, header, and the sha256.

    Keep every value as the string it was in the file.
    """
    raw = Path(path).read_bytes()
    encoding = detect_encoding(raw)
    text = raw.decode(encoding)
    delimiter = detect_delimiter(text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    return Table(rows, list(reader.fieldnames), encoding, delimiter, sha256_of(path), str(path))


# --------------------------------------------------------------------------
# 3. missing values that do not look missing
# --------------------------------------------------------------------------

def is_null(value: str) -> bool:
    """True if `value` is a missing-value placeholder.

    Strip and casefold before comparing against NULL_SENTINELS. Careful: "0" is
    a real value, not a gap. So is "false". Only treat something as null when you
    can justify it - check what the cells actually contain first.
    """
    return value.strip().casefold() in NULL_SENTINELS


def null_inventory(table: Table) -> dict[str, int]:
    """Return {column: count of missing values} for every column."""
    return {c: sum(1 for r in table.rows if is_null(r[c])) for c in table.header}


# --------------------------------------------------------------------------
# 4. which columns are numbers wearing a text costume
# --------------------------------------------------------------------------

def numeric_ratio(table: Table, column: str) -> float:
    """Fraction of the column's *non-null* values that parse as a number.

    Return 0.0 if the column has no non-null values.

    Use Decimal(value) inside try/except InvalidOperation, not float(). A ratio
    of 1.0 means safe to convert; 0.0 means genuine text; anything in between is
    where the interesting damage lives - go and look at those values by hand.
    """
    values = [r[column] for r in table.rows if not is_null(r[column])]
    if not values:
        return 0.0
    parsed = 0
    for v in values:
        try:
            Decimal(v.strip())
            parsed += 1
        except InvalidOperation:
            pass
    return parsed / len(values)


# --------------------------------------------------------------------------
# 5. duplicates
# --------------------------------------------------------------------------

def duplicate_report(table: Table, key: tuple[str, ...] = DEDUPE_KEY) -> dict[str, int]:
    """Return counts of repeated rows.

        {"exact_duplicate_rows": <rows identical across every column>,
         "duplicate_key_rows":   <extra rows sharing a DEDUPE_KEY value>}

    "Extra" means a group of 3 identical keys contributes 2, not 3 - you keep one.

    Zero exact duplicates plus non-zero key duplicates is the common real-world
    shape: the same entity entered twice with small differences.
    """
    exact = len(table.rows) - len({tuple(r.values()) for r in table.rows})
    counts = Counter(tuple(r[c] for c in key) for r in table.rows)
    return {"exact_duplicate_rows": exact,
            "duplicate_key_rows": sum(n - 1 for n in counts.values() if n > 1)}


# --------------------------------------------------------------------------
# 6. the reconciliation check
# --------------------------------------------------------------------------

def reconciliation_buckets(table: Table, use_float: bool = False) -> dict:
    """Compare sum(COMPONENT_SCORES) against TOTAL_COLUMN for every row.

    Return:
        {"exact":        <delta == 0>,
         "within_0.01":  <0 < delta <= 0.01>,
         "beyond_0.01":  <delta > 0.01>,
         "max_delta":    <largest delta seen>}

    `use_float=True` does the same arithmetic with float instead of Decimal. You
    are implementing that path *only* to see how differently it answers - one
    test compares the two and the gap is not subtle.

    Build the tolerance with the same type as the arithmetic: Decimal("0.01")
    for the decimal path, 0.01 for the float path.
    """
    conv = float if use_float else Decimal
    tolerance = 0.01 if use_float else Decimal("0.01")
    buckets = {"exact": 0, "within_0.01": 0, "beyond_0.01": 0}
    max_delta = conv(0)
    for row in table.rows:
        total = conv(row[TOTAL_COLUMN])
        parts = sum(conv(row[c]) for c in COMPONENT_SCORES)
        delta = abs(parts - total)
        if delta > max_delta:
            max_delta = delta
        if delta == 0:
            buckets["exact"] += 1
        elif delta <= tolerance:
            buckets["within_0.01"] += 1
        else:
            buckets["beyond_0.01"] += 1
    buckets["max_delta"] = max_delta
    return buckets


# --------------------------------------------------------------------------
# 7. print the profile
# --------------------------------------------------------------------------

def main() -> None:
    """Print a readable profile: shape, encoding, delimiter, sha256, the ten
    sparsest columns, every column whose numeric_ratio is strictly between 0 and
    1, the duplicate report, and the reconciliation buckets.

    Write it for someone who has never seen this file. If a line would not change
    a decision you make in Step 2, cut it.
    """
    table = read_table(DATA)
    print(f"file      : {table.path}")
    print(f"sha256    : {table.sha256}")
    print(f"encoding  : {table.encoding}   delimiter: {table.delimiter!r}")
    print(f"shape     : {len(table.rows)} rows x {len(table.header)} columns")

    print("\n-- missing values (top 10 columns) --")
    inv = null_inventory(table)
    for col, n in sorted(inv.items(), key=lambda kv: -kv[1])[:10]:
        print(f"  {col:28} {n:5}  ({n / len(table.rows):.0%})")

    print("\n-- columns that are only partly numeric --")
    for col in table.header:
        ratio = numeric_ratio(table, col)
        if 0.0 < ratio < 1.0:
            print(f"  {col:28} {ratio:.1%} numeric")

    print("\n-- duplicates --")
    print(f"  {duplicate_report(table)}")

    print("\n-- reconciliation: 10 scores vs total_cup_points --")
    for mode in (False, True):
        b = reconciliation_buckets(table, use_float=mode)
        print(f"  {'float  ' if mode else 'decimal'}: exact={b['exact']:4}  "
              f"within_0.01={b['within_0.01']:4}  beyond_0.01={b['beyond_0.01']:4}  "
              f"max={b['max_delta']}")


if __name__ == "__main__":
    main()
