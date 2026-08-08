"""
Part 2 tests. Run with:  python -m pytest test_step2.py -q

Ten tests. They check that your loader keeps hold of *where* each row came
from, including the three rows in this file that span several physical lines.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest

import loader

DATA = Path(__file__).parent / "data" / "raw" / "coffee_ratings.csv"
EXPECTED_SHA256 = "ae6fdd58f4a7f77397c11c2657e22be8aa8f746bdc5a74cf479e981bd3c25d5e"


@pytest.fixture(scope="module")
def table():
    return loader.load(DATA)


# -- the basics ------------------------------------------------------------

def test_loads_every_row(table):
    assert len(table.records) == 1339
    assert len(table.header) == 43


def test_source_metadata_is_recorded(table):
    assert table.source.sha256 == EXPECTED_SHA256
    assert table.source.encoding == "utf-8"
    assert table.source.delimiter == ","
    assert table.source.path.endswith("coffee_ratings.csv")


def test_loaded_at_is_timezone_aware_utc(table):
    """A timestamp without a timezone is a bug waiting for a colleague abroad."""
    assert table.source.loaded_at.tzinfo is not None
    assert table.source.loaded_at.utcoffset() == timezone.utc.utcoffset(None)


def test_values_are_all_strings(table):
    """No type guessing in the loader. Cleaning happens in Part 3, not here."""
    first = table.records[0]
    assert all(isinstance(v, str) for v in first.values.values())
    assert first.values["country_of_origin"] == "Ethiopia"
    assert first.values["bag_weight"] == "60 kg"      # still has its unit attached


# -- provenance: the point of this step ------------------------------------

def test_first_and_last_line_numbers(table):
    """Data starts on line 2 because line 1 is the header."""
    assert table.records[0].source_line == 2
    assert table.records[0].row_index == 0
    assert table.records[-1].row_index == 1338


def test_line_numbers_survive_embedded_newlines(table):
    """The file has 1,347 physical lines but only 1,339 data rows.

    If you counted rows instead of asking csv.reader for line_num, the last
    record would claim to be on line 1340 - seven lines off, and every record
    after the first embedded newline would point at the wrong place.
    """
    assert table.records[-1].source_line == 1347
    assert table.records[-1].source_line != len(table.records) + 1


def test_the_three_multiline_records(table):
    """These rows have line breaks inside their values. Real, and in the file.

    row 1083 spans five physical lines - a Taiwanese grading record where four
    separate columns each contain a newline.
    """
    by_index = {r.row_index: r.source_line for r in table.records}
    assert by_index[919] == 922
    assert by_index[961] == 966
    assert by_index[1083] == 1092

    spanning = [r for r in table.records
                if any("\n" in v for v in r.values.values() if v)]
    assert len(spanning) == 3


def test_find_by_line(table):
    """The lookup that makes a reject report actionable."""
    rec = loader.find_by_line(table, 922)
    assert rec is not None
    assert rec.row_index == 919
    assert "\n" in rec.values["owner_1"]
    assert loader.find_by_line(table, 1) is None       # line 1 is the header


# -- it must not be hardcoded to this one file -----------------------------

def test_loader_handles_a_different_encoding_and_delimiter(tmp_path):
    """A cp1252, semicolon-separated file must load without special-casing."""
    p = tmp_path / "other.csv"
    p.write_bytes("name;city\nBrébeuf;Montréal\nSmith;Laval\n".encode("cp1252"))
    t = loader.load(p)
    assert t.source.encoding == "cp1252"
    assert t.source.delimiter == ";"
    assert len(t.records) == 2
    assert t.records[0].values["city"] == "Montréal"
    assert t.records[1].source_line == 3


def test_loading_twice_gives_identical_records(table):
    """Re-running must not change the data. Only loaded_at may differ."""
    again = loader.load(DATA)
    assert again.records == table.records
    assert again.source.sha256 == table.source.sha256
