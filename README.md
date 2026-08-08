# Coffee ratings cleaning pipeline

Takes a real, messy public dataset — 1,339 coffee quality evaluations exported
from the Coffee Quality Institute database — and produces clean, typed,
provenance-tagged records plus a report explaining every change and every
rejection.

**One dependency: pytest.** Everything else is the Python standard library.

```bash
pip install -r requirements.txt
python pipeline.py
python -m pytest -q          # 97 tests
```

```
run 46c73826c228: read 1339 rows -> wrote 1338 (99.9%), rejected 1, deduplicated 0
flagged rows: 11 kinds of change, 1028 flags in total
outputs in out/: clean_coffee.csv, clean_coffee.jsonl, rejects.csv,
                 data_quality_report.md, data_quality_report.json
```

## The data

`data/raw/coffee_ratings.csv` — from
[TidyTuesday 2020-07-07](https://github.com/rfordatascience/tidytuesday/tree/master/data/2020/2020-07-07),
originally the Coffee Quality Institute database.
sha256 `ae6fdd58f4a7f77397c11c2657e22be8aa8f746bdc5a74cf479e981bd3c25d5e`.

What's wrong with it, all verified rather than assumed:

- Missing values written as the literal string `NA`, not blanks — 4,076 of them
- Three rows contain line breaks *inside* a value, so the file has 1,347 physical
  lines but only 1,339 data rows
- `bag_weight` mixes units in one column: `60 kg`, `100 lbs`, bare numbers, and
  two rows that say `1 kg,lbs`
- `altitude` is free text — `1000 msnm`, `1.250 m`, `1100.00 mosl`, `110公尺`,
  `1200-1400` — with a maximum of **190,164 m**, over 20× Everest
- `harvest_year` is free text in 211 rows: `2013/2014`, `Fall 2009`, `4T/2010`
- `Cote d?Ivoire` — an apostrophe destroyed by an encoding round-trip upstream
- 66 rows where the ten component scores don't sum to the stated total

## Pipeline stages

```
load        bytes -> rows, each remembering its physical line number
build       rows -> typed records, or a rejection with a reason
deduplicate before anything is counted or summed
verdicts    reconcile the ten scores against the stated total
write       clean data, rejects, and the report
```

| module | job | tests |
|---|---|---|
| `explore.py` | profile the raw file before touching it | 12 |
| `loader.py` | decode, detect the delimiter, track line numbers | 10 |
| `cleaners.py` | parse text, weights, altitudes, years, dates | 21 |
| `schema.py` | the record contract; invalid records never exist | 12 |
| `quality.py` | deduplication and reconciliation decisions | 10 |
| `writers.py` | clean CSV/JSONL with provenance, plus rejects | 12 |
| `report.py` | the data-quality report, markdown and JSON | 10 |
| `pipeline.py` | one command that runs the lot | 10 |

## Decisions worth defending

**Money-style arithmetic uses `Decimal`, never `float`.** Computing the score
reconciliation in float claims 675 rows are outside a 0.01 tolerance. In exact
decimal arithmetic it is 66. `90.59 - 90.58` lands a hair above 0.01 in binary
floating point, so 609 perfectly good rows get thrown out of tolerance.

**Rows that don't add up are flagged, not rejected.** `total_cup_points` is a
derived column; the ten scores are the measurement. When a summary disagrees with
its inputs, the inputs are the better evidence. Both numbers are written to the
output along with the delta, so nobody has to trust one blindly.

| result | rows |
|---|---|
| exact | 663 |
| off by 0.01 (source rounding) | 609 |
| off by 0.02–0.10 | 65 |
| off by more than 0.10 | 1 — marked `analysis_ready = False` |

**A bad field is not a bad record.** Four rows claim 0 kg bags while shipping 27
to 275 of them and scoring in the 80s. The weight is nulled and flagged; the
evaluation survives.

**Deduplication found nothing, and that is the finding.** The number of duplicates
depends entirely on the key: a strict key (owner + farm + country + year + all ten
scores) finds 0, the ten scores alone find 5, and owner + farm + year + total
finds 28. Every match the looser keys make is a false positive — two coffees from
China and Colombia with identical scores, or one estate's two lots that happen to
total the same. `quality.loose_key` is kept and tested purely to demonstrate the
28 rows the obvious approach would have destroyed.

**Every row is accounted for.** `records_written + rejected + deduplicated ==
rows_read`, asserted in the test suite. Nothing vanishes quietly, and every
rejection appears in `rejects.csv` with its line number and reason.

## Output

`clean_coffee.csv` and `.jsonl` — 1,338 records, each carrying `run_id`,
`source_file`, `source_sha256`, `source_line`, `row_index`, `ingested_at` and
`pipeline_version`. Given any row you can answer "where did this come from and
what was done to it" without re-running anything.

`rejects.csv` — everything that did not make it, with a stage, a reason, and the
original line number.

`data_quality_report.md` / `.json` — what came in, what came out, every change
with a plain-English explanation, and how complete the result is.

`run_id` is a hash of the input's sha256 plus the pipeline version, not a
timestamp — so re-running unchanged input produces identical files, and a repeated
load updates rows instead of duplicating them.

## Re-runnable

```bash
python pipeline.py --input other.csv --outdir results
python pipeline.py --ingested-at 2026-01-01T00:00:00+00:00   # reproducible output
python pipeline.py --min-pass-rate 0.95                      # fail below 95%
```

Exit codes: `0` success, `1` the data failed the quality gate, `2` the setup was
wrong (missing input). A scheduler can tell those apart.

## Known limitations

- **Altitude ranges collapse to their midpoint.** 156 rows. The original range is
  not preserved; only the flag records that it happened.
- **`harvest_year` takes the later year of a season.** `2013/2014` becomes 2014.
  That's a convention, not a fact.
- **Typos are refused, not guessed.** `4T72010` almost certainly means 2010, but
  guessing at typos is how silent corruption starts. 17 rows return nothing.
- **The plausible altitude ceiling of 3,000 m is a judgement**, based on where
  coffee grows. It rejects 15 values, most of which are feet typed into a metres
  column.
- **One curated text fix.** `Cote d?Ivoire` → `Côte d'Ivoire`. The apostrophe was
  destroyed before the file reached us; no algorithm can recover it, so a human
  lookup is the honest repair.
