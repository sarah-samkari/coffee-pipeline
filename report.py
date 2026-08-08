"""
Part 7: the report. The actual deliverable.

Clean data with no explanation is data somebody has to trust blindly. This part
turns the flags you have been collecting since Part 3 into a document that
answers, without anyone having to read your code:

    * how many rows came in, and how many came out
    * what was changed, and what was assumed
    * what was rejected, and why
    * how complete the result is

**The glossary is the point.** `altitude:range_midpoint` means nothing to the
person who asked for this data. "Altitude was given as a range; we used the
midpoint" means something. FLAG_GLOSSARY below is provided - every flag code your
pipeline can emit, in plain English. When you add a flag in future, add its
sentence here in the same commit, or the report degrades into a list of shrugs.

Two outputs: markdown for people, JSON for dashboards and alerts. The JSON is why
build_summary and render_markdown are separate functions - the numbers are
computed once and rendered twice.

Run `python -m pytest test_step7.py -q` until green.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from schema import SCORE_FIELDS
from writers import RunInfo, is_analysis_ready

FLAG_GLOSSARY = {
    "altitude:range_midpoint": "Altitude was given as a range; we used the midpoint",
    "altitude:implausible": "Altitude was impossible (above 3,000 m or negative); left empty",
    "altitude:unparseable": "Altitude text contained no readable number; left empty",
    "bag_weight:unit_missing": "Bag weight had no unit; we assumed kilograms",
    "bag_weight:unit_contradictory": "Bag weight said both kg and lbs; left empty",
    "bag_weight:implausible": "Bag weight was zero or negative; left empty",
    "harvest_year:season_end_year": "Harvest spanned two years; we used the later one",
    "harvest_year:unparseable": "Harvest year could not be read; left empty",
    "total:rounded_in_source": "Scores differ from the stated total by 0.01 (source rounding)",
    "total:disagrees_minor": "Scores differ from the stated total by up to 0.10",
    "total:disagrees_major": "Scores differ from the stated total by more than 0.10; excluded from analysis",
}

COMPLETENESS_FIELDS = ["country_of_origin", "owner", "farm_name", "harvest_year",
                       "altitude_m", "bag_weight_kg", "grading_date"]


def build_summary(rows_in, records, dropped, failures, run: RunInfo) -> dict:
    """Count everything. Return a plain dict - no formatting, no prose.

    Arguments:
        rows_in   how many rows the loader read (1,339)
        records   the clean records that survived
        dropped   the Dropped items from quality.deduplicate
        failures  the (RawRecord, Built) pairs that failed validation
        run       the RunInfo

    Build and return a dict with these keys:

      run_id, source_file, source_sha256, pipeline_version   -> from `run`
      ingested_at                                            -> run.ingested_at.isoformat()

      "funnel": a dict of
          rows_read              = rows_in
          records_built          = len(records) + len(dropped)
          rejected_by_validation = len(failures)
          removed_as_duplicates  = len(dropped)
          records_written        = len(records)

      "flags":   Counter over every flag on every record -> dict(counter.most_common())
      "verdicts": for each record, find the flag starting with "total:" and count
                  the part after the colon; records with no such flag count as
                  "exact"
      "rejects": Counter of built.error.split(":")[0] for each failure, plus
                 item.reason for each dropped item
      "completeness": {name: how many records have that field not None}
                      for each name in COMPLETENESS_FIELDS
      "analysis_ready": how many records satisfy is_analysis_ready

    Use Counter and dict(counter.most_common()) so the biggest numbers come first
    - a reader should meet the 609 before the 2.
    """
    flags = Counter(f for r in records for f in r.flags)
    verdicts = Counter()
    for r in records:
        matched = [f for f in r.flags if f.startswith("total:")]
        verdicts[matched[0].split(":", 1)[1] if matched else "exact"] += 1
    rejects = Counter()
    for _, built in failures:
        rejects[built.error.split(":")[0]] += 1
    for item in dropped:
        rejects[item.reason] += 1
    completeness = {name: sum(1 for r in records if getattr(r, name) is not None)
                    for name in COMPLETENESS_FIELDS}
    return {
        "run_id": run.run_id,
        "source_file": run.source_file,
        "source_sha256": run.source_sha256,
        "ingested_at": run.ingested_at.isoformat(),
        "pipeline_version": run.pipeline_version,
        "funnel": {
            "rows_read": rows_in,
            "records_built": len(records) + len(dropped),
            "rejected_by_validation": len(failures),
            "removed_as_duplicates": len(dropped),
            "records_written": len(records),
        },
        "flags": dict(flags.most_common()),
        "verdicts": dict(verdicts.most_common()),
        "rejects": dict(rejects.most_common()),
        "completeness": completeness,
        "analysis_ready": sum(1 for r in records if is_analysis_ready(r)),
    }


def _table(headers, rows):
    """Render a markdown table. Provided - it is formatting, not learning."""
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def render_markdown(summary: dict) -> str:
    """Turn the summary dict into a readable markdown document.

    Write it for the person who asked for the data, not for yourself. Sections:

      # Data-quality report
        source file, its fingerprint, the run id, pipeline version, timestamp

      ## What came in and what came out
        a _table of the funnel, then a sentence:
        "1338 of 1339 rows survived (99.9%). 1337 are marked ready for analysis."

      ## What we changed, and what we assumed
        a _table with columns: what happened | rows | meaning
        the meaning column is FLAG_GLOSSARY.get(code, "")

      ## Do the scores add up to the stated total?
        a _table of the verdicts

      ## What we rejected
        a _table of the rejects, then a line pointing at rejects.csv

      ## How complete is the clean data?
        a _table of completeness with a percentage column

    Return one string. Build a list of lines and "\n".join(...) it at the end -
    string concatenation in a loop is how reports become unreadable code.
    """
    f = summary["funnel"]
    total = f["rows_read"]
    written = f["records_written"]
    lines = [
        "# Data-quality report",
        "",
        f"**Source:** `{summary['source_file']}`  ",
        f"**File fingerprint:** `{summary['source_sha256'][:16]}...`  ",
        f"**Run:** `{summary['run_id']}` · pipeline v{summary['pipeline_version']} · {summary['ingested_at']}",
        "",
        "## What came in and what came out",
        "",
        _table(["stage", "rows"], [
            ["read from the file", f["rows_read"]],
            ["records built", f["records_built"]],
            ["rejected by validation", f["rejected_by_validation"]],
            ["removed as duplicates", f["removed_as_duplicates"]],
            ["**written to clean file**", f"**{written}**"],
        ]),
        "",
        f"{written} of {total} rows survived ({written / total:.1%}). "
        f"{summary['analysis_ready']} are marked ready for analysis.",
        "",
        "## What we changed, and what we assumed",
        "",
    ]
    if summary["flags"]:
        lines.append(_table(["what happened", "rows", "meaning"],
                            [[code, count, FLAG_GLOSSARY.get(code, "")]
                             for code, count in summary["flags"].items()]))
    else:
        lines.append("_No changes were needed._")
    lines += [
        "",
        "## Do the scores add up to the stated total?",
        "",
        _table(["result", "rows"],
               [[k.replace("_", " "), v] for k, v in summary["verdicts"].items()]),
        "",
        "## What we rejected",
        "",
    ]
    if summary["rejects"]:
        lines.append(_table(["reason", "rows"],
                            [[k, v] for k, v in summary["rejects"].items()]))
        lines.append("")
        lines.append("Every rejected row is listed individually in `rejects.csv`.")
    else:
        lines.append("_Nothing was rejected._")
    lines += [
        "",
        "## How complete is the clean data?",
        "",
        _table(["field", "populated", "of", "%"],
               [[name, n, written, f"{n / written:.0%}"]
                for name, n in summary["completeness"].items()]),
        "",
    ]
    return "\n".join(lines) + "\n"


def write_report(summary: dict, outdir: Path) -> tuple[Path, Path]:
    """Write both files and return their paths.

    Steps:
      1. outdir.mkdir(parents=True, exist_ok=True)
      2. write render_markdown(summary) to outdir/"data_quality_report.md"
      3. write json.dumps(summary, indent=2, ensure_ascii=False) to
         outdir/"data_quality_report.json"
      4. return (md_path, json_path)

    Both use encoding="utf-8".
    """
    outdir.mkdir(parents=True, exist_ok=True)
    md_path = outdir / "data_quality_report.md"
    json_path = outdir / "data_quality_report.json"
    md_path.write_text(render_markdown(summary), encoding="utf-8")
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return md_path, json_path
