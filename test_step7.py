"""
Part 7 tests. Run with:  python -m pytest test_step7.py -q

Ten tests. Half check the numbers, half check that the document a human reads
actually explains them.
"""

import datetime as dt
import json

import pytest

import loader
import quality as Q
import report as R
import writers as W
from schema import build_record

FROZEN = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module")
def summary():
    table = loader.load()
    built = [(r, build_record(r, table.source.sha256)) for r in table.records]
    records = [b.record for _, b in built if b.record]
    failures = [(r, b) for r, b in built if b.record is None]
    kept, dropped = Q.deduplicate(records)
    Q.apply_verdicts(kept)
    run = W.RunInfo("coffee_ratings.csv", table.source.sha256, FROZEN)
    return R.build_summary(len(table.records), kept, dropped, failures, run)


# -- the numbers -----------------------------------------------------------

def test_funnel_accounts_for_every_row(summary):
    """Rows in must equal rows out plus rows explained. No leakage."""
    f = summary["funnel"]
    assert f["rows_read"] == 1339
    assert f["records_written"] == 1338
    assert (f["records_written"] + f["rejected_by_validation"]
            + f["removed_as_duplicates"]) == f["rows_read"]


def test_flag_counts(summary):
    assert summary["flags"] == {
        "total:rounded_in_source": 609,
        "altitude:range_midpoint": 156,
        "harvest_year:season_end_year": 129,
        "total:disagrees_minor": 65,
        "bag_weight:unit_missing": 27,
        "harvest_year:unparseable": 17,
        "altitude:implausible": 15,
        "bag_weight:implausible": 4,
        "altitude:unparseable": 3,
        "bag_weight:unit_contradictory": 2,
        "total:disagrees_major": 1,
    }


def test_flags_are_ordered_biggest_first(summary):
    """A reader should meet the 609 before the 2."""
    counts = list(summary["flags"].values())
    assert counts == sorted(counts, reverse=True)


def test_verdicts_and_analysis_ready(summary):
    assert summary["verdicts"] == {"exact": 663, "rounded_in_source": 609,
                                   "disagrees_minor": 65, "disagrees_major": 1}
    assert summary["analysis_ready"] == 1337


def test_rejects(summary):
    assert summary["rejects"] == {"country_of_origin": 1}


def test_completeness(summary):
    c = summary["completeness"]
    assert c["country_of_origin"] == 1338      # required, so always present
    assert c["grading_date"] == 1338
    assert c["altitude_m"] == 1095
    assert c["harvest_year"] == 1275
    assert c["farm_name"] == 978


# -- the document ----------------------------------------------------------

def test_report_is_markdown_with_the_expected_sections(summary):
    md = R.render_markdown(summary)
    assert md.startswith("# Data-quality report")
    for heading in ["## What came in and what came out",
                    "## What we changed, and what we assumed",
                    "## Do the scores add up to the stated total?",
                    "## What we rejected",
                    "## How complete is the clean data?"]:
        assert heading in md


def test_every_flag_in_the_report_is_explained_in_plain_english(summary):
    """The difference between a report and a wall of codes."""
    md = R.render_markdown(summary)
    for code in summary["flags"]:
        assert code in md
        assert R.FLAG_GLOSSARY[code] in md
    assert "we assumed kilograms" in md
    assert "we used the midpoint" in md


def test_report_states_the_headline_numbers(summary):
    md = R.render_markdown(summary)
    assert "1339" in md and "1338" in md
    assert "99.9%" in md
    assert "rejects.csv" in md


def test_write_report_produces_both_files(summary, tmp_path):
    md_path, json_path = R.write_report(summary, tmp_path / "out")
    assert md_path.exists() and json_path.exists()
    assert md_path.read_text(encoding="utf-8").startswith("# Data-quality report")
    reloaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert reloaded["funnel"]["records_written"] == 1338
    assert reloaded["flags"]["altitude:range_midpoint"] == 156
