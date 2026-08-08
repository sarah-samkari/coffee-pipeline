"""
Step 1 tests. Run with:  python -m pytest test_step1.py -q

These fail until you implement the functions in explore.py. Every expected number
below was measured on the pinned input file, so a green suite means your profiler
agrees with reality — not with your assumptions about it.

Read a failing test before you fix it. Each one is checking a specific way that
real exports lie to you.
"""

from decimal import Decimal
from pathlib import Path

import pytest

import explore

DATA = Path(__file__).parent / "data" / "raw" / "coffee_ratings.csv"

# The exact bytes this whole exercise is pinned to. If this test ever fails, you
# are looking at a different file than the one your results describe.
EXPECTED_SHA256 = "ae6fdd58f4a7f77397c11c2657e22be8aa8f746bdc5a74cf479e981bd3c25d5e"


@pytest.fixture(scope="module")
def table():
    return explore.read_table(DATA)


# -- 1. pin the input ------------------------------------------------------

def test_input_is_the_file_we_think_it_is():
    assert explore.sha256_of(DATA) == EXPECTED_SHA256


def test_shape():
    t = explore.read_table(DATA)
    assert len(t.rows) == 1339
    assert len(t.header) == 43
    assert t.header[0] == "total_cup_points"


# -- 2. encoding and delimiter, detected rather than assumed ---------------

def test_encoding_detected(table):
    assert table.encoding == "utf-8"


def test_delimiter_detected(table):
    assert table.delimiter == ","


def test_encoding_detector_handles_a_non_utf8_file(tmp_path):
    """cp1252 bytes must not be silently mangled or crash the detector."""
    p = tmp_path / "latin.csv"
    p.write_bytes("name;city\nBrébeuf;Montréal\n".encode("cp1252"))
    raw = p.read_bytes()
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")           # sanity: this file really is not utf-8
    assert explore.detect_encoding(raw) == "cp1252"


# -- 3. missing values that do not look missing ----------------------------

def test_literal_NA_counts_as_missing():
    """This file writes missing values as the *string* 'NA', not as blanks."""
    assert explore.is_null("NA") is True
    assert explore.is_null("  n/a ") is True
    assert explore.is_null("") is True
    assert explore.is_null("0") is False          # zero is a value, not a gap
    assert explore.is_null("Colombia") is False


def test_null_inventory(table):
    inv = explore.null_inventory(table)
    # 4,076 = blanks + literal "NA" + 14 cells holding a bare "-". All 14 sit in
    # identity columns (ico_number, producer, farm_name), so "-" means "none"
    # here rather than being real data. Sentinel sets are a judgement call you
    # must make per dataset - check before you add one.
    assert sum(inv.values()) == 4076
    assert sum(1 for n in inv.values() if n > 0) == 19
    assert inv["lot_number"] == 1064
    assert inv["total_cup_points"] == 0


# -- 4. which columns are numbers wearing a text costume -------------------

def test_numeric_ratio(table):
    assert explore.numeric_ratio(table, "total_cup_points") == 1.0
    assert explore.numeric_ratio(table, "country_of_origin") == 0.0
    # altitude is *mostly* numeric with junk mixed in - the interesting case
    assert 0.5 < explore.numeric_ratio(table, "altitude") < 1.0


# -- 5. duplicates ---------------------------------------------------------

def test_duplicate_report(table):
    rep = explore.duplicate_report(table)
    assert rep["exact_duplicate_rows"] == 0        # no lazy byte-for-byte repeats
    assert rep["duplicate_key_rows"] == 21         # but the business key repeats


# -- 6. the reconciliation check, and the float trap -----------------------

def test_reconciliation_with_decimal(table):
    """Ten component scores should sum to total_cup_points."""
    b = explore.reconciliation_buckets(table)
    assert b["exact"] == 664
    assert b["within_0.01"] == 609
    assert b["beyond_0.01"] == 66
    assert b["max_delta"] == Decimal("0.50")


def test_float_arithmetic_would_have_lied_to_you(table):
    """The whole reason money and scores get parsed as Decimal.

    Same data, same tolerance, same bucketing rule - only the arithmetic type
    differs. Floats report 675 rows outside a 0.01 tolerance; exact decimal
    arithmetic reports 66. The float answer is wrong: 90.59 - 90.58 is 0.01,
    but in binary floating point it lands just above 0.01 and falls out of
    tolerance. Ten times more "bad" rows than actually exist.
    """
    f = explore.reconciliation_buckets(table, use_float=True)
    d = explore.reconciliation_buckets(table, use_float=False)
    assert f["beyond_0.01"] == 675
    assert d["beyond_0.01"] == 66
    assert f["beyond_0.01"] > d["beyond_0.01"] * 10


def test_the_zero_score_row_exists(table):
    """One coffee scores 0.00 on every component. It is not a missing value,
    it is a real row that will wreck any average you compute."""
    zeros = [r for r in table.rows if r["total_cup_points"].strip() in ("0", "0.0", "0.00")]
    assert len(zeros) == 1
