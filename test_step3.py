"""
Part 3 tests. Run with:  python -m pytest test_step3.py -q

Every example below is a real value copied out of coffee_ratings.csv. Nothing is
invented. The last test runs your parsers across all 1,339 rows and checks the
totals - that is the one that proves the parsers survive contact with the file.
"""

import datetime as dt
from decimal import Decimal

import pytest

import cleaners as C
import loader

# -- 1. text ---------------------------------------------------------------

def test_clean_text_collapses_whitespace_and_newlines():
    assert C.clean_text("Lin, Che-Hao Krude 林哲豪\n") == "Lin, Che-Hao Krude 林哲豪"
    assert C.clean_text("  metad   plc ") == "metad plc"
    assert C.clean_text("Blossom Valley International\n") == "Blossom Valley International"


def test_clean_text_recognises_missing():
    assert C.clean_text("NA") is None
    assert C.clean_text("   ") is None
    assert C.clean_text(None) is None
    assert C.clean_text("0") == "0"          # zero is a value, not a gap


def test_clean_text_applies_the_curated_fix():
    """The apostrophe was destroyed upstream; only a human lookup can restore it."""
    assert C.clean_text("Cote d?Ivoire") == "Côte d'Ivoire"


# -- 2. bag weight ---------------------------------------------------------

def test_bag_weight_kg():
    assert C.parse_bag_weight("60 kg").value == Decimal("60")
    assert C.parse_bag_weight("1 kg").flag is None


def test_bag_weight_pounds_convert_to_kg():
    assert C.parse_bag_weight("100 lbs").value == Decimal("45.359")
    assert C.parse_bag_weight("5 lbs").value == Decimal("2.268")


def test_bag_weight_without_a_unit_is_flagged_not_rejected():
    """19 rows just say "6". Probably kg - but say so out loud."""
    assert C.parse_bag_weight("6") == (Decimal("6.000"), "unit_missing")


def test_bag_weight_that_contradicts_itself_is_refused():
    """Two rows say "kg,lbs". There is no right answer, so do not pick one."""
    assert C.parse_bag_weight("2 kg,lbs") == (None, "unit_contradictory")


def test_bag_weight_missing():
    assert C.parse_bag_weight("NA") == (None, "missing")


# -- 3. altitude -----------------------------------------------------------

def test_altitude_plain_metres():
    assert C.parse_altitude("1000 m", "m").value == Decimal("1000")
    assert C.parse_altitude("1100 m.o.s.l.", "m").value == Decimal("1100")
    assert C.parse_altitude("1000 msnm", "m").value == Decimal("1000")
    assert C.parse_altitude("110公尺", "m").value == Decimal("110")


def test_altitude_feet_convert_to_metres():
    assert C.parse_altitude("3280", "ft").value == Decimal("999.7")


def test_altitude_ranges_take_the_midpoint():
    assert C.parse_altitude("1050 - 1850 msnm", "m") == (Decimal("1450.0"), "range_midpoint")
    assert C.parse_altitude("1200-1400", "m") == (Decimal("1300.0"), "range_midpoint")
    assert C.parse_altitude("100/2000", "m") == (Decimal("1050.0"), "range_midpoint")


def test_altitude_range_dash_is_not_a_minus_sign():
    """The bug that ate 156 good rows the first time I wrote this parser.

    Matching "-?\\d+" reads "1200-1400" as 1200 and -1400, whose midpoint is
    -100, which then fails the plausibility check. Handle a leading minus before
    you tokenise, and treat every other hyphen as a separator.
    """
    assert C.parse_altitude("1200-1400", "m").value == Decimal("1300")
    assert C.parse_altitude("-1", "m") == (None, "implausible")


def test_altitude_european_thousands_separator():
    """"1.250 m" is 1,250 metres. "1100.00 mosl" is 1,100."""
    assert C.parse_altitude("1.250 m", "m").value == Decimal("1250")
    assert C.parse_altitude("1100.00 mosl", "m").value == Decimal("1100")


def test_altitude_impossible_values_are_refused():
    """Coffee does not grow at 11 km. Nor at 190 km."""
    assert C.parse_altitude("11000 metros", "m") == (None, "implausible")
    assert C.parse_altitude("190164", "m") == (None, "implausible")


def test_altitude_missing():
    assert C.parse_altitude("NA", "m") == (None, "missing")


# -- 4. harvest year -------------------------------------------------------

def test_year_plain():
    assert C.parse_year("2014") == (2014, None)


def test_year_spanning_two_seasons_takes_the_end():
    for raw in ("2013/2014", "2013 / 2014", "2013-2014"):
        assert C.parse_year(raw) == (2014, "season_end_year")
    assert C.parse_year("Sept 2009 - April 2010") == (2010, "season_end_year")


def test_year_buried_in_text():
    assert C.parse_year("Fall 2009") == (2009, None)
    assert C.parse_year("4T/2010") == (2010, None)
    assert C.parse_year("23 July 2010") == (2010, None)


def test_year_refuses_to_guess():
    """"4T72010" is a typo. Guessing 2010 from it is how silent corruption starts."""
    assert C.parse_year("4T72010") == (None, "unparseable")
    assert C.parse_year("TEST") == (None, "unparseable")
    assert C.parse_year("mmm") == (None, "unparseable")
    assert C.parse_year("08/09 crop") == (None, "unparseable")
    assert C.parse_year("Abril - Julio") == (None, "unparseable")


# -- 5. grading date -------------------------------------------------------

def test_grading_date():
    assert C.parse_grading_date("April 4th, 2015") == (dt.date(2015, 4, 4), None)
    assert C.parse_grading_date("May 31st, 2010") == (dt.date(2010, 5, 31), None)
    assert C.parse_grading_date("November 15th, 2017\n") == (dt.date(2017, 11, 15), None)
    assert C.parse_grading_date("NA") == (None, "missing")


# -- 6. the whole file -----------------------------------------------------

@pytest.fixture(scope="module")
def records():
    return loader.load().records


def test_parsers_across_all_1339_rows(records):
    """The real test: run every parser over the actual file and count outcomes."""

    def tally(fn):
        results = [fn(r) for r in records]
        flags = {}
        for p in results:
            if p.flag:
                flags[p.flag] = flags.get(p.flag, 0) + 1
        return sum(1 for p in results if p.value is not None), flags

    parsed, flags = tally(lambda r: C.parse_bag_weight(r.values["bag_weight"]))
    assert parsed == 1337
    assert flags == {"unit_missing": 27, "unit_contradictory": 2}

    parsed, flags = tally(lambda r: C.parse_altitude(r.values["altitude"],
                                                     r.values["unit_of_measurement"]))
    assert parsed == 1095
    assert flags == {"missing": 226, "range_midpoint": 156,
                     "implausible": 15, "unparseable": 3}

    parsed, flags = tally(lambda r: C.parse_year(r.values["harvest_year"]))
    assert parsed == 1275
    assert flags == {"missing": 47, "season_end_year": 129, "unparseable": 17}

    parsed, flags = tally(lambda r: C.parse_grading_date(r.values["grading_date"]))
    assert parsed == 1339          # every single date parses
    assert flags == {}
