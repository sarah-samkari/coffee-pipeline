"""
Part 5 tests. Run with:  python -m pytest test_step5.py -q

Ten tests. Several of them exist to prove a *negative* - that the obvious
approach would have quietly destroyed real data.
"""

from collections import Counter
from decimal import Decimal

import pytest

import loader
import quality as Q
from schema import build_record


@pytest.fixture(scope="module")
def records():
    table = loader.load()
    return [b.record for b in (build_record(r, table.source.sha256)
                               for r in table.records) if b.record]


# -- duplicates ------------------------------------------------------------

def test_the_strict_key_finds_no_duplicates(records):
    """The honest result: this dataset has none.

    "We checked and found none" is a real finding. Silently dropping rows to a
    convenient key is not.
    """
    assert len(records) == 1338
    assert Q.find_duplicate_groups(records) == {}
    kept, dropped = Q.deduplicate(records)
    assert len(kept) == 1338
    assert dropped == []


def test_the_loose_key_would_have_deleted_28_real_evaluations(records):
    """Same data, worse key, 28 rows destroyed.

    owner + farm + year + total looks reasonable until you read what it catches:
    Pereira Estate 2010 appears twice with total 86.17, but one scores aroma
    8.17 and the other 8.42. Two different lots, not one lot entered twice.
    """
    kept, dropped = Q.deduplicate(records, key=Q.loose_key)
    assert len(dropped) == 28
    assert len(kept) == 1310


def test_loose_key_groups_contain_genuinely_different_scores(records):
    """Proof that the loose key's matches are not duplicates."""
    groups = Q.find_duplicate_groups(records, key=Q.loose_key)
    differing = [g for g in groups.values()
                 if len({(r.aroma, r.flavor, r.body) for r in g}) > 1]
    assert differing, "expected groups whose scores differ despite matching totals"


def test_deduplicate_keeps_the_earliest_and_records_what_it_dropped(records):
    """A deletion nobody can audit is a loss, not a deletion."""
    twin = records[5]
    duplicate = type(twin)(**{**twin.__dict__, "source_line": twin.source_line + 500})
    kept, dropped = Q.deduplicate(records + [duplicate])
    assert len(kept) == 1338
    assert len(dropped) == 1
    assert dropped[0].record.source_line == twin.source_line + 500   # the later one went
    assert dropped[0].kept_source_line == twin.source_line           # in favour of this
    assert dropped[0].reason == "duplicate"


def test_business_key_includes_the_measurement(records):
    """Two rows are the same event only if what was measured agrees too."""
    key = Q.business_key(records[0])
    assert records[0].aroma in key
    assert records[0].cupper_points in key
    assert records[0].country_of_origin in key


# -- reconciliation --------------------------------------------------------

class _Fake:
    def __init__(self, delta):
        self.total_delta = Decimal(delta)
        self.flags = []


def test_verdict_tiers():
    assert Q.verdict(_Fake("0")) == "exact"
    assert Q.verdict(_Fake("0.01")) == "rounded_in_source"
    assert Q.verdict(_Fake("-0.01")) == "rounded_in_source"     # sign must not matter
    assert Q.verdict(_Fake("0.02")) == "disagrees_minor"
    assert Q.verdict(_Fake("0.10")) == "disagrees_minor"
    assert Q.verdict(_Fake("0.11")) == "disagrees_major"
    assert Q.verdict(_Fake("-0.50")) == "disagrees_major"


def test_apply_verdicts_flags_everything_except_exact():
    rows = [_Fake("0"), _Fake("0.01"), _Fake("0.05"), _Fake("0.50")]
    tally = Q.apply_verdicts(rows)
    assert tally == Counter({"exact": 1, "rounded_in_source": 1,
                             "disagrees_minor": 1, "disagrees_major": 1})
    assert rows[0].flags == []                       # nothing to tell anyone
    assert rows[1].flags == ["total:rounded_in_source"]
    assert rows[3].flags == ["total:disagrees_major"]


def test_verdicts_across_the_whole_file(records):
    """The real distribution. 609 rows sit exactly on the rounding boundary."""
    tally = Q.apply_verdicts(records)
    assert tally == Counter({"exact": 663, "rounded_in_source": 609,
                             "disagrees_minor": 65, "disagrees_major": 1})


def test_the_single_major_disagreement(records):
    """Line 1238: a Mexican coffee whose components sum to 78.83, stated 78.33.

    One row out of 1,338 deserves a human looking at it. That is a tractable
    number - which is the entire point of tiering rather than rejecting.
    """
    Q.apply_verdicts(records)
    major = [r for r in records if "total:disagrees_major" in r.flags]
    assert len(major) == 1
    assert major[0].source_line == 1238
    assert major[0].country_of_origin == "Mexico"
    assert abs(major[0].total_delta) == Decimal("0.50")


def test_nothing_was_rejected_by_reconciliation(records):
    """Every record survives. The disagreement is recorded, not resolved.

    total_cup_points is derived; the ten scores are the measurement. When a
    summary disagrees with its inputs, the inputs are better evidence.
    """
    Q.apply_verdicts(records)
    assert len(records) == 1338
    assert all(r.total_cup_points_computed is not None for r in records)
    assert all(r.total_cup_points_stated is not None for r in records)
