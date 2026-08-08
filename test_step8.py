"""
Part 8 tests. Run with:  python -m pytest test_step8.py -q

Ten tests, all end-to-end: they run the real pipeline over the real file into a
temporary folder and check what lands on disk.
"""

import csv
import datetime as dt
import json

import pytest

import pipeline

FROZEN = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
DATA = pipeline.DEFAULT_INPUT


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    outdir = tmp_path_factory.mktemp("out")
    summary = pipeline.run(DATA, outdir, ingested_at=FROZEN)
    return summary, outdir


def test_all_five_outputs_are_written(result):
    _, outdir = result
    for name in ["clean_coffee.csv", "clean_coffee.jsonl", "rejects.csv",
                 "data_quality_report.md", "data_quality_report.json"]:
        assert (outdir / name).exists(), name
        assert (outdir / name).stat().st_size > 0


def test_the_summary_is_the_expected_shape(result):
    summary, _ = result
    assert summary["funnel"]["rows_read"] == 1339
    assert summary["funnel"]["records_written"] == 1338
    assert summary["analysis_ready"] == 1337
    assert summary["run_id"] == "46c73826c228"


def test_clean_file_row_count_matches_the_report(result):
    """The report must describe the file that was actually written."""
    summary, outdir = result
    with open(outdir / "clean_coffee.csv", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == summary["funnel"]["records_written"]


def test_every_row_is_accounted_for(result):
    """Written + rejected + deduplicated == read. Nothing vanishes."""
    summary, outdir = result
    f = summary["funnel"]
    with open(outdir / "rejects.csv", encoding="utf-8") as handle:
        rejects = list(csv.DictReader(handle))
    assert len(rejects) == f["rejected_by_validation"] + f["removed_as_duplicates"]
    assert f["records_written"] + len(rejects) == f["rows_read"]


def test_flags_survive_into_the_written_file(result):
    _, outdir = result
    with open(outdir / "clean_coffee.csv", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert sum(1 for r in rows if "altitude:range_midpoint" in r["flags"]) == 156
    assert sum(1 for r in rows if r["analysis_ready"] == "False") == 1


def test_running_twice_produces_identical_files(tmp_path):
    """The definition of re-runnable: same input, same bytes."""
    a, b = tmp_path / "a", tmp_path / "b"
    pipeline.run(DATA, a, ingested_at=FROZEN)
    pipeline.run(DATA, b, ingested_at=FROZEN)
    for name in ["clean_coffee.csv", "clean_coffee.jsonl", "rejects.csv",
                 "data_quality_report.md"]:
        assert (a / name).read_bytes() == (b / name).read_bytes(), name


def test_cli_returns_zero_on_success(tmp_path, capsys):
    code = pipeline.main(["--input", str(DATA), "--outdir", str(tmp_path),
                          "--ingested-at", FROZEN.isoformat()])
    assert code == 0
    out = capsys.readouterr().out
    assert "1339" in out and "1338" in out


def test_cli_fails_the_run_when_the_pass_rate_is_too_low(tmp_path):
    """The nightly-job guard: publish worse data, or go red? Go red."""
    code = pipeline.main(["--input", str(DATA), "--outdir", str(tmp_path),
                          "--min-pass-rate", "1.0"])
    assert code == 1


def test_cli_returns_two_when_the_input_is_missing(tmp_path):
    """Exit codes are an interface: 0 fine, 1 bad data, 2 bad setup."""
    code = pipeline.main(["--input", str(tmp_path / "nope.csv"),
                          "--outdir", str(tmp_path)])
    assert code == 2


def test_report_json_matches_the_returned_summary(result):
    summary, outdir = result
    on_disk = json.loads((outdir / "data_quality_report.json").read_text(encoding="utf-8"))
    assert on_disk["funnel"] == summary["funnel"]
    assert on_disk["flags"] == summary["flags"]
