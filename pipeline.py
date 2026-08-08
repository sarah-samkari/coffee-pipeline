"""
Part 8: one command that runs the whole thing.

Everything is built. This file wires it together and gives it a front door, so
the project stops being seven modules you know how to drive and becomes something
you can hand to somebody else.

    python pipeline.py
    python pipeline.py --input other.csv --outdir results
    python pipeline.py --min-pass-rate 0.95

The stage order is the argument of the whole project, and it is worth reading
once as a single sequence:

    load        bytes -> rows, each remembering its physical line
    build       rows -> typed records, or a rejection with a reason
    deduplicate BEFORE anything is counted or summed
    verdicts    reconcile the scores against the stated total
    write       clean data, rejects, and the report

Two flags earn their place:

**--ingested-at** freezes the timestamp so two runs produce byte-identical files.
That is how the idempotency test can exist at all.

**--min-pass-rate** makes the pipeline fail loudly. Run it nightly with
`--min-pass-rate 0.95` and the day an upstream change breaks 10% of the file, the
job goes red instead of quietly publishing worse data. A pipeline that cannot fail
is a pipeline nobody checks.

Run `python -m pytest test_step8.py -q` until green, then `python pipeline.py`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import loader
from quality import apply_verdicts, deduplicate
from report import build_summary, write_report
from schema import build_record
from writers import RunInfo, write_clean_csv, write_clean_jsonl, write_rejects_csv

DEFAULT_INPUT = Path("data/raw/coffee_ratings.csv")
DEFAULT_OUTDIR = Path("out")


def run(input_path: Path = DEFAULT_INPUT, outdir: Path = DEFAULT_OUTDIR,
        ingested_at: dt.datetime | None = None) -> dict:
    """Run every stage and write every output. Return the summary dict.

    Steps:
      1. ingested_at = ingested_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
      2. table = loader.load(input_path)
      3. built = [(raw, build_record(raw, table.source.sha256)) for raw in table.records]
         Keep the pairs. The reject file needs the raw row's line number, and
         Built does not carry it.
      4. records  = the built records that are not None
         failures = the (raw, built) pairs where the record is None
      5. kept, dropped = deduplicate(records)
      6. apply_verdicts(kept)
      7. run_info = RunInfo(source_file=Path(input_path).name,
                            source_sha256=table.source.sha256,
                            ingested_at=ingested_at)
      8. write_clean_csv / write_clean_jsonl / write_rejects_csv into outdir
      9. summary = build_summary(len(table.records), kept, dropped, failures, run_info)
     10. write_report(summary, outdir), then return summary

    Note step 5 comes before step 6, and both come before step 9. Deduplicate
    before you count anything, or every number in the report counts some rows
    twice.
    """
    ingested_at = ingested_at or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    table = loader.load(input_path)
    built = [(raw, build_record(raw, table.source.sha256)) for raw in table.records]
    records = [b.record for _, b in built if b.record is not None]
    failures = [(raw, b) for raw, b in built if b.record is None]

    kept, dropped = deduplicate(records)
    apply_verdicts(kept)

    run_info = RunInfo(source_file=Path(input_path).name,
                       source_sha256=table.source.sha256,
                       ingested_at=ingested_at)

    write_clean_csv(kept, run_info, outdir / "clean_coffee.csv")
    write_clean_jsonl(kept, run_info, outdir / "clean_coffee.jsonl")
    write_rejects_csv(failures, dropped, outdir / "rejects.csv")

    summary = build_summary(len(table.records), kept, dropped, failures, run_info)
    write_report(summary, outdir)
    return summary


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run the pipeline, print a summary. Return an exit code.

    Steps:
      1. argparse.ArgumentParser(description=...) with four arguments:
             --input          type=Path, default=DEFAULT_INPUT
             --outdir         type=Path, default=DEFAULT_OUTDIR
             --ingested-at    type=dt.datetime.fromisoformat, default=None
             --min-pass-rate  type=float, default=0.0
      2. args = parser.parse_args(argv)
      3. if not args.input.exists(): print an error to sys.stderr and return 2.
         Exit codes are an interface: 0 fine, 1 the data failed, 2 the setup was
         wrong. A caller can tell those apart; "it printed something red" cannot.
      4. summary = run(args.input, args.outdir, args.ingested_at)
      5. compute pass_rate = records_written / rows_read and print three lines:
         what happened, how many flags, and where the outputs are
      6. if pass_rate < args.min_pass_rate: print a FAIL line to sys.stderr and
         return 1
      7. return 0
    """
    parser = argparse.ArgumentParser(
        description="Clean the coffee ratings export and report what changed.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTDIR)
    parser.add_argument("--ingested-at", type=dt.datetime.fromisoformat, default=None,
                        help="freeze the timestamp (ISO 8601) for reproducible output")
    parser.add_argument("--min-pass-rate", type=float, default=0.0,
                        help="exit non-zero if fewer than this share of rows survive")
    args = parser.parse_args(argv)

    if not args.input.exists():
        print(f"error: input file not found: {args.input}", file=sys.stderr)
        return 2

    summary = run(args.input, args.outdir, args.ingested_at)
    f = summary["funnel"]
    pass_rate = f["records_written"] / f["rows_read"]

    print(f"run {summary['run_id']}: read {f['rows_read']} rows -> wrote "
          f"{f['records_written']} ({pass_rate:.1%}), rejected "
          f"{f['rejected_by_validation']}, deduplicated {f['removed_as_duplicates']}")
    print(f"flagged rows: {sum(1 for _ in summary['flags'])} kinds of change, "
          f"{sum(summary['flags'].values())} flags in total")
    print(f"outputs in {args.outdir}/: clean_coffee.csv, clean_coffee.jsonl, "
          f"rejects.csv, data_quality_report.md, data_quality_report.json")

    if pass_rate < args.min_pass_rate:
        print(f"FAIL: pass rate {pass_rate:.1%} is below the required "
              f"{args.min_pass_rate:.1%}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
