"""
Part 3: the cleaning functions.

Five small parsers. Each takes one messy string and returns a `Parsed` pair:
the value it managed to extract, and a *flag* saying what it had to assume.

    Parsed(Decimal("45.359"), None)          # clean conversion, nothing assumed
    Parsed(Decimal("6"), "unit_missing")     # a number, but nobody said kg or lbs
    Parsed(None, "implausible")              # refused to guess

**The flag is the whole design.** A parser that returns only a value forces you to
choose between throwing data away and pretending everything was fine. Returning
the value *and* what you assumed lets Part 7 report it honestly:
"27 bag weights had no unit; we assumed kg."

Rules for this part:

1. **Never invent a value.** If you cannot read it, return None with a flag. A
   wrong number is far more damaging than a missing one, because it looks fine.
2. **One function, one job.** `parse_year` does not know about altitudes. Small
   functions are the only ones you can test properly.
3. **Flags are a fixed vocabulary**, not free text - Part 7 counts them.

Run `python -m pytest test_step3.py -q` until green.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import NamedTuple

# --------------------------------------------------------------------------
# provided for you - constants and one helper
# --------------------------------------------------------------------------

NULL_SENTINELS = {"", "na", "n/a", "null", "none", "nan", "unknown", "?", "-"}

# Damage that cannot be repaired by an algorithm, only by a human who knows the
# right answer. The apostrophe in "Cote d?Ivoire" was destroyed upstream - the
# information is simply gone, so a curated lookup is the honest fix.
KNOWN_TEXT_FIXES = {"Cote d?Ivoire": "Côte d'Ivoire"}

LB_TO_KG = Decimal("0.45359237")
FT_TO_M = Decimal("0.3048")

# Coffee is not grown above ~2,800 m. Anything higher is a data-entry error -
# usually feet typed into a column labelled metres.
MAX_PLAUSIBLE_ALTITUDE_M = Decimal("3000")

# Words and symbols that appear alongside altitude numbers and mean nothing to us.
ALTITUDE_NOISE = re.compile(
    r"(m\.?o\.?s\.?l\.?|msnm|masl|metros|meters|meter|mts|mt|m|ft|feet|公尺|\+|~|approx\.?)",
    re.I)

# A 4-digit year, but only when it is not glued to other digits. "4T72010" must
# NOT quietly become 2010 - that is a typo, and guessing at typos is how silent
# corruption starts.
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


class Parsed(NamedTuple):
    """A parsed value plus what had to be assumed to get it."""
    value: object = None
    flag: str | None = None


def _to_decimal(token: str) -> Decimal | None:
    """Turn one numeric token into a Decimal, or None if it isn't one.

    Provided because of one subtlety you already met in Part 1: "1.250" in this
    file means one thousand two hundred and fifty, not 1.25. Exactly three digits
    after a single dot is a European thousands separator, so it gets removed.
    "1100.00" has two digits after the dot, so the dot is a real decimal point.
    """
    token = token.replace(",", "")
    if re.fullmatch(r"\d+\.\d{3}", token):
        token = token.replace(".", "")
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


# --------------------------------------------------------------------------
# 1. text
# --------------------------------------------------------------------------

def clean_text(value: str | None) -> str | None:
    """Tidy one text value. Return None if it means "missing".

    Steps:
      1. if value is None, return None
      2. `unicodedata.normalize("NFKC", value)` - collapses lookalike characters
         into one canonical form
      3. replace every run of whitespace with a single space, then strip.
         `re.sub(r"\\s+", " ", s).strip()` does all of it, including the newlines
         inside those three multi-line rows from Part 2
      4. if the result casefolded is in NULL_SENTINELS, return None
      5. return KNOWN_TEXT_FIXES.get(s, s) - the curated fix if there is one,
         otherwise the cleaned string unchanged
    """
    if value is None:
        return None
    s = unicodedata.normalize("NFKC", value)
    s = re.sub(r"\s+", " ", s).strip()
    if s.casefold() in NULL_SENTINELS:
        return None
    return KNOWN_TEXT_FIXES.get(s, s)


# --------------------------------------------------------------------------
# 2. weight: everything becomes kilograms
# --------------------------------------------------------------------------

def parse_bag_weight(value: str | None) -> Parsed:
    """Convert a bag weight to kilograms.

        "60 kg"     -> Parsed(Decimal("60.000"), None)
        "100 lbs"   -> Parsed(Decimal("45.359"), None)
        "6"         -> Parsed(Decimal("6.000"), "unit_missing")
        "2 kg,lbs"  -> Parsed(None, "unit_contradictory")
        "NA"        -> Parsed(None, "missing")

    Steps:
      1. clean_text it; None -> Parsed(None, "missing")
      2. casefold and check for "kg" and "lb" in the string
      3. if BOTH appear, the source contradicts itself. Do not pick one -
         Parsed(None, "unit_contradictory")
      4. find the first number: re.search(r"\\d+(?:\\.\\d+)?", s), then _to_decimal
         no number -> Parsed(None, "unparseable")
      5. lbs -> multiply by LB_TO_KG. kg -> as-is. Neither -> as-is but flag
         "unit_missing", because you assumed
      6. round with .quantize(Decimal("0.001"))
    """
    s = clean_text(value)
    if s is None:
        return Parsed(None, "missing")
    low = s.casefold()
    has_kg, has_lb = "kg" in low, "lb" in low
    if has_kg and has_lb:
        return Parsed(None, "unit_contradictory")
    number = re.search(r"\d+(?:\.\d+)?", s)
    if not number:
        return Parsed(None, "unparseable")
    amount = _to_decimal(number.group())
    if amount is None:
        return Parsed(None, "unparseable")
    if has_lb:
        return Parsed((amount * LB_TO_KG).quantize(Decimal("0.001")), None)
    if has_kg:
        return Parsed(amount.quantize(Decimal("0.001")), None)
    return Parsed(amount.quantize(Decimal("0.001")), "unit_missing")


# --------------------------------------------------------------------------
# 3. altitude: everything becomes metres
# --------------------------------------------------------------------------

def parse_altitude(value: str | None, unit: str | None) -> Parsed:
    """Convert an altitude to metres, refusing anything impossible.

        "1000 m", "m"          -> Parsed(Decimal("1000.0"), None)
        "3280", "ft"           -> Parsed(Decimal("999.7"), None)
        "1050 - 1850 msnm","m" -> Parsed(Decimal("1450.0"), "range_midpoint")
        "11000 metros", "m"    -> Parsed(None, "implausible")

    Steps:
      1. clean_text it; None -> Parsed(None, "missing")
      2. ALTITUDE_NOISE.sub(" ", s) to strip the unit words
      3. **if what remains starts with "-", return Parsed(None, "implausible")**
         Do this BEFORE looking for numbers. A hyphen means two things here:
         minus, and "range from-to". My first version of this parser matched
         "-?\\d+" and read "1200-1400" as 1200 and -1400, averaging to -100.
         Handle the genuine negative first, then treat every later hyphen as a
         separator.
      4. find unsigned numbers: re.findall(r"\\d+(?:[.,]\\d+)?", stripped), run
         each through _to_decimal, drop the Nones
         none left -> Parsed(None, "unparseable")
      5. two or more numbers means a range: take the midpoint
         (min + max) / 2, and flag "range_midpoint"
      6. if the unit column says "ft" (clean it first), multiply by FT_TO_M
      7. .quantize(Decimal("0.1"))
      8. outside 0 .. MAX_PLAUSIBLE_ALTITUDE_M -> Parsed(None, "implausible")
      9. otherwise Parsed(metres, flag)
    """
    s = clean_text(value)
    if s is None:
        return Parsed(None, "missing")
    stripped = ALTITUDE_NOISE.sub(" ", s)
    if stripped.strip().startswith("-"):
        return Parsed(None, "implausible")
    tokens = re.findall(r"\d+(?:[.,]\d+)?", stripped)
    numbers = [n for n in (_to_decimal(t) for t in tokens) if n is not None]
    if not numbers:
        return Parsed(None, "unparseable")
    flag = None
    if len(numbers) >= 2:
        metres, flag = (min(numbers) + max(numbers)) / 2, "range_midpoint"
    else:
        metres = numbers[0]
    if (clean_text(unit) or "m").casefold() == "ft":
        metres = metres * FT_TO_M
    metres = metres.quantize(Decimal("0.1"))
    if not (Decimal("0") <= metres <= MAX_PLAUSIBLE_ALTITUDE_M):
        return Parsed(None, "implausible")
    return Parsed(metres, flag)


# --------------------------------------------------------------------------
# 4. harvest year
# --------------------------------------------------------------------------

def parse_year(value: str | None) -> Parsed:
    """Pull a harvest year out of free text.

        "2014"                   -> Parsed(2014, None)
        "2013/2014"              -> Parsed(2014, "season_end_year")
        "Sept 2009 - April 2010" -> Parsed(2010, "season_end_year")
        "TEST"                   -> Parsed(None, "unparseable")

    Steps:
      1. clean_text it; None -> Parsed(None, "missing")
      2. YEAR_RE.findall(s) and turn each into int
         none -> Parsed(None, "unparseable")
      3. more than one *distinct* year means a season spanning two years. Take
         max() and flag "season_end_year" - a harvest is named for when it
         finished. Write that convention down; it is a choice, not a fact.
      4. otherwise return the single year with no flag
    """
    s = clean_text(value)
    if s is None:
        return Parsed(None, "missing")
    years = [int(y) for y in YEAR_RE.findall(s)]
    if not years:
        return Parsed(None, "unparseable")
    if len(set(years)) > 1:
        return Parsed(max(years), "season_end_year")
    return Parsed(years[0], None)


# --------------------------------------------------------------------------
# 5. grading date
# --------------------------------------------------------------------------

def parse_grading_date(value: str | None) -> Parsed:
    """Parse "April 4th, 2015" into a real date object.

    Steps:
      1. clean_text it (this also removes the trailing newline on two of them);
         None -> Parsed(None, "missing")
      2. strip the ordinal suffix: re.sub(r"(\\d+)(st|nd|rd|th)", r"\\1", s, flags=re.I)
         turns "April 4th, 2015" into "April 4, 2015"
      3. dt.datetime.strptime(s, "%B %d, %Y").date() inside try/except ValueError
         failure -> Parsed(None, "unparseable")
    """
    s = clean_text(value)
    if s is None:
        return Parsed(None, "missing")
    s = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", s, flags=re.I)
    try:
        return Parsed(dt.datetime.strptime(s, "%B %d, %Y").date(), None)
    except ValueError:
        return Parsed(None, "unparseable")
