"""
Part 5: duplicates and reconciliation. The heart of the project.

Everything so far was mechanical: read the file, parse the values, check the
rules. This part is where you make *judgements*, and where the pipeline stops
being a script and starts being an argument you could defend in a meeting.

Two questions, neither of which has a technically correct answer:

    1. Are two rows the same coffee?
    2. What do we do when the scores do not add up to the stated total?

Run `python -m pytest test_step5.py -q` until green.


WHY DEDUPLICATION IS DANGEROUS
------------------------------
Your Part 1 profile reported 21 duplicate keys. Investigating them properly (in
the tests below) shows something uncomfortable: the number of duplicates in this
file is entirely a consequence of which key you choose.

    key                                    duplicates found
    owner + farm + country + year + scores        0
    the ten scores alone                          5
    owner + farm + year + stated total           28

And when you look at what the looser keys caught, every one is a false positive:

  * Two coffees with ten identical scores - one from China, one from Colombia,
    different farms, different grading dates. Scores move in steps of about 0.08,
    so two coffees landing on the same ten values is a coincidence, not a copy.

  * "Pereira Estate, 2010, total 86.17" appears twice - but one scores aroma 8.17
    and the other 8.42. Two different lots from one estate that happened to total
    the same. Deleting either would destroy a real evaluation.

The strict key finds nothing, and that is the honest answer: **this dataset has
no duplicates.** Reporting "we checked, and found none" is a real result. Running
drop_duplicates() on a convenient subset of columns and quietly losing 28 rows is
not.

The rule to take away: a duplicate is two records describing *the same event*. If
your key does not include the thing being measured, it is not a duplicate key.


WHAT TO DO WITH ROWS THAT DO NOT ADD UP
---------------------------------------
1,338 records, sorted by how far the ten scores are from the stated total:

    exact                        663
    off by 0.01                  609     <- the source rounded each column
    off by 0.02 to 0.10           65
    off by more than 0.10          1     <- line 1238, Mexico, off by 0.50

We keep all of them, flagged by tier, because `total_cup_points` is a *derived*
column - it is arithmetic performed on the ten scores by someone else, once. The
ten scores are the measurement. When a summary disagrees with its inputs, the
inputs are the better evidence, and rejecting the row lets a bad summary destroy
good data.

The flag preserves the disagreement so a reader can decide for themselves.
Rejecting would destroy it, and nobody could ever audit the decision.

If this were invoice line items and a stated total, the right answer would be the
opposite - reject the invoice - because money has an authority structure that
cupping scores do not. Same check, opposite action, because the domain differs.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable

from schema import SCORE_FIELDS, CoffeeRecord

# One cent of a point. The source rounded each column to 2dp, so a gap this size
# is arithmetic, not error.
ROUNDING_TOLERANCE = Decimal("0.01")

# Beyond this, somebody typed something wrong rather than rounded it.
MINOR_TOLERANCE = Decimal("0.10")


def business_key(record: CoffeeRecord) -> tuple:
    """The identity of one evaluation: who, where, when, and what was measured.

    Return a tuple of:
        owner, farm_name, country_of_origin, harvest_year,
        then all ten score fields (use SCORE_FIELDS and getattr)

    The scores are in the key deliberately. Two rows are only the same event if
    the measurement agrees too.
    """
    return ((record.owner, record.farm_name, record.country_of_origin,
             record.harvest_year)
            + tuple(getattr(record, name) for name in SCORE_FIELDS))


def loose_key(record: CoffeeRecord) -> tuple:
    """A deliberately bad key, kept so the tests can demonstrate the damage.

    Return: owner, farm_name, harvest_year, total_cup_points_stated.

    This one finds 28 "duplicates", every one of them a different evaluation
    that happens to share a total. Never ship this.
    """
    return (record.owner, record.farm_name, record.harvest_year,
            record.total_cup_points_stated)


@dataclass
class Dropped:
    """A record that was removed, and what it was removed in favour of."""
    record: CoffeeRecord
    kept_source_line: int
    reason: str = "duplicate"


def find_duplicate_groups(records, key: Callable = business_key) -> dict:
    """Group records by key and return only the groups with more than one member.

    Steps:
      1. groups = defaultdict(list)
      2. for each record: groups[key(record)].append(record)
      3. return {k: v for k, v in groups.items() if len(v) > 1}

    Use this to *look* at suspected duplicates before deleting anything. Deciding
    a key is right without reading the rows it catches is how good data dies.
    """
    groups = defaultdict(list)
    for record in records:
        groups[key(record)].append(record)
    return {k: v for k, v in groups.items() if len(v) > 1}


def deduplicate(records, key: Callable = business_key):
    """Return (kept, dropped).

    Steps:
      1. seen = {}, kept = [], dropped = []
      2. loop over records sorted by source_line, so the earliest occurrence
         wins and the result does not depend on dictionary ordering
      3. k = key(record). If k is already in seen, append
         Dropped(record, seen[k].source_line) to dropped. Otherwise record it in
         seen and append to kept.
      4. return kept, dropped

    Note what `dropped` carries: the record itself, and the line of the row that
    displaced it. A deletion nobody can audit is not a deletion, it is a loss.
    """
    seen = {}
    kept = []
    dropped = []
    for record in sorted(records, key=lambda r: r.source_line):
        k = key(record)
        if k in seen:
            dropped.append(Dropped(record, seen[k].source_line))
        else:
            seen[k] = record
            kept.append(record)
    return kept, dropped


def verdict(record: CoffeeRecord) -> str:
    """Classify one record by how far its scores are from its stated total.

    Return exactly one of:
        "exact"              delta is 0
        "rounded_in_source"  delta <= ROUNDING_TOLERANCE
        "disagrees_minor"    delta <= MINOR_TOLERANCE
        "disagrees_major"    anything larger

    Use abs(record.total_delta) - a total that is too low is just as wrong as one
    that is too high.
    """
    delta = abs(record.total_delta)
    if delta == 0:
        return "exact"
    if delta <= ROUNDING_TOLERANCE:
        return "rounded_in_source"
    if delta <= MINOR_TOLERANCE:
        return "disagrees_minor"
    return "disagrees_major"


def apply_verdicts(records) -> Counter:
    """Attach a verdict flag to every record and return the tally.

    Steps:
      1. tally = Counter()
      2. for each record: v = verdict(record); tally[v] += 1
      3. if v is not "exact", append f"total:{v}" to record.flags
      4. return tally

    "exact" gets no flag because there is nothing to tell anyone. Flags are for
    things a reader needs to know about.
    """
    tally = Counter()
    for record in records:
        v = verdict(record)
        tally[v] += 1
        if v != "exact":
            record.flags.append(f"total:{v}")
    return tally
