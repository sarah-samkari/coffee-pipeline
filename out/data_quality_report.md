# Data-quality report

**Source:** `coffee_ratings.csv`  
**File fingerprint:** `ae6fdd58f4a7f773...`  
**Run:** `46c73826c228` · pipeline v1.0.0 · 2026-08-08T23:03:00+00:00

## What came in and what came out

| stage | rows |
|---|---|
| read from the file | 1339 |
| records built | 1338 |
| rejected by validation | 1 |
| removed as duplicates | 0 |
| **written to clean file** | **1338** |

1338 of 1339 rows survived (99.9%). 1337 are marked ready for analysis.

## What we changed, and what we assumed

| what happened | rows | meaning |
|---|---|---|
| total:rounded_in_source | 609 | Scores differ from the stated total by 0.01 (source rounding) |
| altitude:range_midpoint | 156 | Altitude was given as a range; we used the midpoint |
| harvest_year:season_end_year | 129 | Harvest spanned two years; we used the later one |
| total:disagrees_minor | 65 | Scores differ from the stated total by up to 0.10 |
| bag_weight:unit_missing | 27 | Bag weight had no unit; we assumed kilograms |
| harvest_year:unparseable | 17 | Harvest year could not be read; left empty |
| altitude:implausible | 15 | Altitude was impossible (above 3,000 m or negative); left empty |
| bag_weight:implausible | 4 | Bag weight was zero or negative; left empty |
| altitude:unparseable | 3 | Altitude text contained no readable number; left empty |
| bag_weight:unit_contradictory | 2 | Bag weight said both kg and lbs; left empty |
| total:disagrees_major | 1 | Scores differ from the stated total by more than 0.10; excluded from analysis |

## Do the scores add up to the stated total?

| result | rows |
|---|---|
| exact | 663 |
| rounded in source | 609 |
| disagrees minor | 65 |
| disagrees major | 1 |

## What we rejected

| reason | rows |
|---|---|
| country_of_origin | 1 |

Every rejected row is listed individually in `rejects.csv`.

## How complete is the clean data?

| field | populated | of | % |
|---|---|---|---|
| country_of_origin | 1338 | 1338 | 100% |
| owner | 1331 | 1338 | 99% |
| farm_name | 978 | 1338 | 73% |
| harvest_year | 1275 | 1338 | 95% |
| altitude_m | 1095 | 1338 | 82% |
| bag_weight_kg | 1332 | 1338 | 100% |
| grading_date | 1338 | 1338 | 100% |

