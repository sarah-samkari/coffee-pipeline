"""
Part 6 tests. Run with:  python -m pytest test_step6.py -q

Twelve tests. They write real files into a temporary folder, read them back, and
check the contents - because "the function ran without error" is not the same as
"the file is correct".
"""

import csv
import datetime as dt
import json

import pytest

import loader
import quality as Q
import writers as W
from schema import build_record

FROZEN = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module")
def pipeline_state():
    table = loader.load()
    built = [(r, build_record(r, table.source.sha256)) for r in table.records]
    records = [b.record for _, b in built if b.record]
    failures = [(r, b) for r, b in built if b.record is None]
    kept, dropped = Q.deduplicate(records)
    Q.apply_verdicts(kept)
    run = W.RunInfo(source_file="coffee_ratings.csv",
                    source_sha256=table.source.sha256, ingested_at=FROZEN)
    return kept, failures, dropped, run


# -- run identity ----------------------------------------------------------

def test_run_id_is_content_addressed(pipeline_state):
    """Same input plus same code version means the same id. Not a timestamp."""
    _, _, _, run = pipeline_state
    same = W.RunInfo(source_file="anything.csv", source_sha256=run.source_sha256,
                     ingested_at=dt.datetime.now(dt.timezone.utc))
    assert run.run_id == same.run_id
    assert len(run.run_id) == 12

    other = W.RunInfo(source_file="x.csv", source_sha256="0" * 64, ingested_at=FROZEN)
    assert other.run_id != run.run_id


# -- one row ---------------------------------------------------------------

def test_record_to_row_shape_and_provenance(pipeline_state):
    kept, _, _, run = pipeline_state
    row = W.record_to_row(kept[0], run)
    assert list(row.keys()) == W.CLEAN_COLUMNS
    assert row["source_line"] == 2
    assert row["source_file"] == "coffee_ratings.csv"
    assert len(row["source_sha256"]) == 64
    assert row["ingested_at"] == FROZEN.isoformat()
    assert row["pipeline_version"] == W.PIPELINE_VERSION


def test_decimals_are_written_as_plain_strings(pipeline_state):
    """format(v, "f") never produces scientific notation. str() sometimes does."""
    kept, _, _, run = pipeline_state
    row = W.record_to_row(kept[0], run)
    assert row["bag_weight_kg"] == "60.000"
    assert row["total_cup_points_stated"] == "90.58"
    assert row["total_delta"] == "0.01"
    assert "E" not in row["bag_weight_kg"].upper()


def test_dates_and_nulls(pipeline_state):
    kept, _, _, run = pipeline_state
    row = W.record_to_row(kept[0], run)
    assert row["grading_date"] == "2015-04-04"
    no_farm = next(r for r in kept if r.farm_name is None)
    assert W.record_to_row(no_farm, run)["farm_name"] == ""


def test_flags_are_pipe_joined(pipeline_state):
    kept, _, _, run = pipeline_state
    flagged = next(r for r in kept if len(r.flags) >= 2)
    assert "|" in W.record_to_row(flagged, run)["flags"]


# -- the clean csv ---------------------------------------------------------

def test_clean_csv_contents(pipeline_state, tmp_path):
    kept, _, _, run = pipeline_state
    path = tmp_path / "out" / "clean_coffee.csv"
    assert W.write_clean_csv(kept, run, path) == 1338
    assert path.exists()

    with open(path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1338
    assert rows[0]["country_of_origin"] == "Ethiopia"
    assert sum(1 for r in rows if r["flags"]) == 822


def test_clean_csv_has_no_blank_lines(pipeline_state, tmp_path):
    """The Windows newline="" trap: without it every second line is empty."""
    kept, _, _, run = pipeline_state
    path = tmp_path / "clean.csv"
    W.write_clean_csv(kept[:5], run, path)
    text = path.read_text(encoding="utf-8")
    assert "\n\n" not in text.replace("\r\n", "\n")


def test_analysis_ready_marks_only_the_major_disagreement(pipeline_state, tmp_path):
    kept, _, _, run = pipeline_state
    path = tmp_path / "clean.csv"
    W.write_clean_csv(kept, run, path)
    with open(path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    not_ready = [r for r in rows if r["analysis_ready"] == "False"]
    assert len(not_ready) == 1
    assert not_ready[0]["source_line"] == "1238"


# -- the jsonl -------------------------------------------------------------

def test_jsonl_round_trips(pipeline_state, tmp_path):
    kept, _, _, run = pipeline_state
    path = tmp_path / "clean.jsonl"
    assert W.write_clean_jsonl(kept, run, path) == 1338
    lines = path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1338
    first = json.loads(lines[0])
    assert isinstance(first["flags"], list)          # a real list, not "a|b"
    assert first["total_cup_points_stated"] == "90.58"   # still a string
    assert first["source_line"] == 2


def test_jsonl_keeps_non_ascii_readable(pipeline_state, tmp_path):
    """ensure_ascii=False: 林哲豪 stays 林哲豪."""
    kept, _, _, run = pipeline_state
    path = tmp_path / "clean.jsonl"
    W.write_clean_jsonl(kept, run, path)
    assert "林哲豪" in path.read_text(encoding="utf-8")


# -- the rejects file ------------------------------------------------------

def test_rejects_file_explains_every_loss(pipeline_state, tmp_path):
    """1,339 rows in, 1,338 out. This file is the missing one."""
    _, failures, dropped, _ = pipeline_state
    path = tmp_path / "rejects.csv"
    assert W.write_rejects_csv(failures, dropped, path) == 1

    with open(path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["stage"] == "validation"
    assert rows[0]["reason"] == "country_of_origin"
    assert rows[0]["source_line"] == "1206"
    assert "required" in rows[0]["detail"]


def test_writing_twice_gives_identical_files(pipeline_state, tmp_path):
    """Re-running must not change the output. Same input, same bytes."""
    kept, _, _, run = pipeline_state
    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    W.write_clean_csv(kept, run, first)
    W.write_clean_csv(kept, run, second)
    assert first.read_bytes() == second.read_bytes()
