"""
Part 4 tests. Run with:  python -m pytest test_step4.py -q

Twelve tests: the record's rules, the builder, and what happens across all
1,339 real rows. No third-party libraries required.
"""

import datetime as dt
from decimal import Decimal

import pytest

import loader
from schema import SCORE_FIELDS, Built, CoffeeRecord, RecordInvalid, build_record

SHA = "ae6fdd58f4a7f77397c11c2657e22be8aa8f746bdc5a74cf479e981bd3c25d5e"


@pytest.fixture(scope="module")
def table():
    return loader.load()


@pytest.fixture(scope="module")
def built(table):
    return [build_record(r, table.source.sha256) for r in table.records]


def _valid_kwargs(**overrides):
    data = dict(source_line=2, row_index=0, source_sha256=SHA, species="Arabica",
                owner="metad plc", country_of_origin="Ethiopia", farm_name="metad plc",
                bag_weight_kg="60", number_of_bags="300", altitude_m="2075",
                harvest_year="2014", grading_date=dt.date(2015, 4, 4),
                total_cup_points_stated="90.58",
                **{f: "8.5" for f in SCORE_FIELDS})
    data.update(overrides)
    return data


# -- the record's rules ----------------------------------------------------

def test_a_valid_record_builds():
    r = CoffeeRecord(**_valid_kwargs())
    assert r.country_of_origin == "Ethiopia"
    assert r.grading_date.year == 2015
    assert r.number_of_bags == 300              # coerced from the string "300"
    assert isinstance(r.bag_weight_kg, Decimal)


def test_totals_are_computed_automatically():
    """Both numbers are kept: what the file claimed, and what the parts add to."""
    r = CoffeeRecord(**_valid_kwargs())
    assert r.total_cup_points_computed == Decimal("85.0")      # 10 x 8.5
    assert r.total_delta == Decimal("85.0") - Decimal("90.58")


def test_impossible_altitude_is_refused():
    """The 190,164 m value can never reach your clean data from any code path."""
    with pytest.raises(RecordInvalid) as exc:
        CoffeeRecord(**_valid_kwargs(altitude_m="190164"))
    assert exc.value.field_name == "altitude_m"


def test_score_out_of_range_is_refused():
    with pytest.raises(RecordInvalid):
        CoffeeRecord(**_valid_kwargs(aroma="11"))


def test_unknown_species_is_refused():
    with pytest.raises(RecordInvalid):
        CoffeeRecord(**_valid_kwargs(species="Liberica"))


def test_missing_country_is_refused():
    with pytest.raises(RecordInvalid):
        CoffeeRecord(**_valid_kwargs(country_of_origin=None))


def test_unknown_field_is_refused():
    """A typo in a field name is a bug. Python's dataclass catches it for free."""
    with pytest.raises(TypeError):
        CoffeeRecord(**_valid_kwargs(altitude_meters="2000"))


# -- the builder -----------------------------------------------------------

def test_build_record_on_the_first_row(table):
    b = build_record(table.records[0], table.source.sha256)
    assert isinstance(b, Built) and b.record is not None
    r = b.record
    assert r.country_of_origin == "Ethiopia"
    assert r.bag_weight_kg == Decimal("60")         # "60 kg" -> 60
    assert r.harvest_year == 2014
    assert r.grading_date == dt.date(2015, 4, 4)
    assert r.source_line == 2                       # provenance survived
    assert r.total_cup_points_stated == Decimal("90.58")
    assert r.total_cup_points_computed == Decimal("90.59")
    assert r.total_delta == Decimal("0.01")


def test_flags_are_named_field_colon_reason(built):
    """Part 7 counts these, so they need a predictable shape."""
    all_flags = {f for b in built for f in b.flags}
    assert "altitude:range_midpoint" in all_flags
    assert "harvest_year:season_end_year" in all_flags
    assert all(":" in f for f in all_flags)
    assert not any(f.endswith(":missing") for f in all_flags)  # missing is not a decision


def test_zero_weight_bags_are_flagged_not_rejected(built):
    """Four rows claim 0 kg bags while shipping 27-275 of them.

    Their scores are perfectly good. Nulling one field beats destroying the row.
    """
    zero_weight = [b for b in built if "bag_weight:implausible" in b.flags]
    assert len(zero_weight) == 4
    assert all(b.record is not None for b in zero_weight)
    assert all(b.record.bag_weight_kg is None for b in zero_weight)


# -- the whole file --------------------------------------------------------

def test_exactly_one_row_is_rejected(built):
    """1,338 of 1,339 build. The one that fails has no country of origin."""
    ok = [b for b in built if b.record is not None]
    rejected = [b for b in built if b.record is None]
    assert len(ok) == 1338
    assert len(rejected) == 1
    assert "country_of_origin" in rejected[0].error


def test_flag_counts_across_the_file(built):
    counts = {}
    for b in built:
        for f in b.flags:
            counts[f] = counts.get(f, 0) + 1
    assert counts == {
        "altitude:range_midpoint": 156,
        "harvest_year:season_end_year": 129,
        "bag_weight:unit_missing": 27,
        "harvest_year:unparseable": 17,
        "altitude:implausible": 15,
        "bag_weight:implausible": 4,
        "altitude:unparseable": 3,
        "bag_weight:unit_contradictory": 2,
    }
    assert sum(1 for b in built if b.flags) == 314
