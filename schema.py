"""
Part 4: write down what "valid" means, so the computer checks it instead of you.

So far nothing has *rejected* anything. Your parsers return values and flags; the
loader returns strings. This part introduces the contract: a `CoffeeRecord` either
exists and obeys every rule, or it does not exist at all.

**No third-party libraries.** Pydantic is the usual tool for this, but it ships a
compiled component that is not yet available for the newest Python versions. The
40 lines below do the same job with the standard library - and you get to see how
validation actually works instead of importing a black box.

The machinery is written for you. Read it, then write `build_record` at the bottom.

Two ideas worth pausing on:

**Rules live in one place.** `altitude_m` carries `ge=0, le=3000` right here in
the record. Nobody can write a 190,164 m altitude into your clean data, from any
code path, ever. That is what a schema buys you.

**A bad field is not always a bad record.** Four rows say their bags weigh 0 kg
while carrying 27 to 275 bags and scoring in the 80s. Destroying those evaluations
over one nonsense column would repeat the mistake we avoided with the 66 rows whose
totals are off by 0.05. Null the field, flag it, keep the record.

Run `python -m pytest test_step4.py -q` until green.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, fields
from decimal import Decimal, InvalidOperation

import cleaners as C
from loader import RawRecord

SCORE_FIELDS = ["aroma", "flavor", "aftertaste", "acidity", "body", "balance",
                "uniformity", "clean_cup", "sweetness", "cupper_points"]


class RecordInvalid(ValueError):
    """Raised when a value breaks a rule. Carries which field and why."""

    def __init__(self, field_name: str, message: str):
        self.field_name = field_name
        self.message = message
        super().__init__(f"{field_name}: {message}")


def _decimal(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _check(name: str, value, rules: dict):
    """Apply one field's rules to one value. This is the entire validation engine.

    Each field below declares its rules in `metadata=`, and __post_init__ runs
    them all. That is, in miniature, what pydantic does for you.
    """

    if value is None:
        if rules.get("required"):
            raise RecordInvalid(name, "is required but missing")
        return None
    coerce = rules.get("coerce")
    if coerce is not None:
        try:
            value = coerce(value)
        except (TypeError, ValueError, InvalidOperation, ArithmeticError):
            raise RecordInvalid(name, f"{value!r} is not a valid {coerce.__name__}")
    if "choices" in rules and value not in rules["choices"]:
        raise RecordInvalid(name, f"{value!r} must be one of {sorted(rules['choices'])}")
    if "gt" in rules and not value > rules["gt"]:
        raise RecordInvalid(name, f"must be greater than {rules['gt']}, got {value}")
    if "ge" in rules and not value >= rules["ge"]:
        raise RecordInvalid(name, f"must be at least {rules['ge']}, got {value}")
    if "le" in rules and not value <= rules["le"]:
        raise RecordInvalid(name, f"must be at most {rules['le']}, got {value}")
    if "min_length" in rules and len(value) < rules["min_length"]:
        raise RecordInvalid(name, f"must be at least {rules['min_length']} characters")
    return value


def score() -> object:
    return field(metadata={"required": True, "coerce": _decimal, "ge": 0, "le": 10})


@dataclass
class CoffeeRecord:
    source_line: int = field(metadata={"required": True, "coerce": int, "ge": 1})
    row_index: int = field(metadata={"required": True, "coerce": int, "ge": 0})
    source_sha256: str = field(metadata={"required": True, "min_length": 64})
    species: str = field(metadata={"required": True, "choices": {"Arabica", "Robusta"}})
    country_of_origin: str = field(metadata={"required": True, "min_length": 2})
    number_of_bags: int = field(metadata={"required": True, "coerce": int, "ge": 0})
    grading_date: dt.date = field(metadata={"required": True})
    total_cup_points_stated: Decimal = field(
        metadata={"required": True, "coerce": _decimal, "ge": 0, "le": 100})
    aroma: Decimal = score()
    flavor: Decimal = score()
    aftertaste: Decimal = score()
    acidity: Decimal = score()
    body: Decimal = score()
    balance: Decimal = score()
    uniformity: Decimal = score()
    clean_cup: Decimal = score()
    sweetness: Decimal = score()
    cupper_points: Decimal = score()
    owner: str | None = field(default=None, metadata={})
    farm_name: str | None = field(default=None, metadata={})
    bag_weight_kg: Decimal | None = field(
        default=None, metadata={"coerce": _decimal, "gt": 0})
    altitude_m: Decimal | None = field(
        default=None, metadata={"coerce": _decimal, "ge": 0, "le": 3000})
    harvest_year: int | None = field(
        default=None, metadata={"coerce": int, "ge": 1990, "le": 2030})
    total_cup_points_computed: Decimal | None = None
    total_delta: Decimal | None = None
    flags: list[str] = field(default_factory=list)

    def __post_init__(self):
        """Runs automatically after the dataclass is constructed.

        Validate every field that declared rules, then derive the totals. If any
        check raises, the object never finishes being built - there is no such
        thing as a half-valid CoffeeRecord.
        """
        for f in fields(self):
            if f.metadata:
                setattr(self, f.name, _check(f.name, getattr(self, f.name), f.metadata))
        if not isinstance(self.grading_date, dt.date):
            raise RecordInvalid("grading_date", "must be a date object")
        computed = sum(getattr(self, name) for name in SCORE_FIELDS)
        self.total_cup_points_computed = computed
        self.total_delta = computed - self.total_cup_points_stated


@dataclass
class Built:
    record: CoffeeRecord | None
    flags: list[str] = field(default_factory=list)
    error: str | None = None


def build_record(raw: RawRecord, source_sha256: str) -> Built:
    """Turn one RawRecord into one CoffeeRecord.

    Returns Built(record, flags) on success, or Built(None, flags, error) if the
    record broke a rule. Never raises.

    Steps:

      1. `v = raw.values` for convenience, and `flags: list[str] = []`

      2. Write a small helper so every parser result is handled the same way:

             def take(name, parsed):
                 if parsed.flag and parsed.flag != "missing":
                     flags.append(f"{name}:{parsed.flag}")
                 return parsed.value

         Note it ignores the "missing" flag. Missing is not an assumption you
         made - it is simply absent, and the None value already says so. Only
         record what you *decided*.

      3. Parse the bag weight with take("bag_weight", ...). Then: if the result
         is not None and is <= 0, append the flag "bag_weight:implausible" and
         set it to None. Four rows claim 0 kg bags; their scores are fine.

      4. Build a dict with these keys:
           source_line, row_index  -> from raw
           source_sha256           -> the argument
           species, owner, country_of_origin, farm_name -> C.clean_text(v[...])
           bag_weight_kg           -> from step 3
           number_of_bags          -> v["number_of_bags"] (a string; the record
                                      coerces it to int for you)
           altitude_m              -> take("altitude", C.parse_altitude(
                                          v["altitude"], v["unit_of_measurement"]))
           harvest_year            -> take("harvest_year", C.parse_year(...))
           grading_date            -> take("grading_date", C.parse_grading_date(...))
           total_cup_points_stated -> v["total_cup_points"]
           flags                   -> flags
         then loop over SCORE_FIELDS adding each one from v.

      5. `return Built(CoffeeRecord(**data), flags)` inside a try, and catch
         `RecordInvalid as exc`. On failure: `return Built(None, flags, str(exc))`.

         A rejection has to say which field and why, or your Part 7 report will
         be a list of shrugs. RecordInvalid already formats it that way:
         "country_of_origin: is required but missing".
    """
    v = raw.values
    flags: list[str] = []

    def take(name, parsed):
        if parsed.flag and parsed.flag != "missing":
            flags.append(f"{name}:{parsed.flag}")
        return parsed.value

    bag_weight = take("bag_weight", C.parse_bag_weight(v["bag_weight"]))
    if bag_weight is not None and bag_weight <= 0:
        flags.append("bag_weight:implausible")
        bag_weight = None

    data = {
        "source_line": raw.source_line,
        "row_index": raw.row_index,
        "source_sha256": source_sha256,
        "species": C.clean_text(v["species"]),
        "owner": C.clean_text(v["owner"]),
        "country_of_origin": C.clean_text(v["country_of_origin"]),
        "farm_name": C.clean_text(v["farm_name"]),
        "bag_weight_kg": bag_weight,
        "number_of_bags": v["number_of_bags"],
        "altitude_m": take("altitude", C.parse_altitude(v["altitude"], v["unit_of_measurement"])),
        "harvest_year": take("harvest_year", C.parse_year(v["harvest_year"])),
        "grading_date": take("grading_date", C.parse_grading_date(v["grading_date"])),
        "total_cup_points_stated": v["total_cup_points"],
        "flags": flags,
    }
    for name in SCORE_FIELDS:
        data[name] = v[name]

    try:
        return Built(CoffeeRecord(**data), flags)
    except RecordInvalid as exc:
        return Built(None, flags, str(exc))
