"""Score inputs from a FHIR R4 Bundle, with explicit missingness and freshness.

`news2_from_bundle`, `qsofa_from_bundle`, `curb65_from_bundle` and `bmi_from_bundle`
read coded Observations for ONE patient and return either a complete score or
`{"status": "incomplete", "result": None, ...}` naming each input that could not be
used. Values are never imputed. Pure functions: no I/O, no storage.

Mapping, unit conversions, exclusion rules and sources: docs/fhir.md.
"""

from __future__ import annotations

import math
import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from numbers import Real
from typing import Any, Optional

from . import scores
from .inputs import exact, pressures_possible

LOINC = "http://loinc.org"
SNOMED = "http://snomed.info/sct"
UCUM = "http://unitsofmeasure.org"
OBSERVATION_CATEGORY = "http://terminology.hl7.org/CodeSystem/observation-category"
BP_PANEL = "85354-9"
USABLE_STATUSES = frozenset({"final", "amended", "corrected"})
# Taken back, or never completed: such a record says nothing about the patient.
WITHDRAWN_STATUSES = frozenset({"entered-in-error", "cancelled"})
# Not yet verified: a final result for the same time replaces it.
INTERIM_STATUSES = frozenset({"registered", "preliminary"})
# Not "history" (contains superseded versions) or request/response bundles.
BUNDLE_TYPES = frozenset({"searchset", "collection", "document"})
# FHIR servers use both "previous" and "prev" for the page before this one.
OTHER_PAGES = frozenset({"next", "previous", "prev"})
_RELATIVE = re.compile(r"[A-Za-z]+/[A-Za-z0-9.-]{1,64}")
_RESTFUL_URL = re.compile(rf"(https?://.+)/{_RELATIVE.pattern}")
# The only references that name one patient outside their own resource. "#p" is local
# to one Observation, so the same text in two Observations can mean two people.
_PATIENT_REFERENCE = re.compile(r"(?:https?://[^#]+/)?Patient/[A-Za-z0-9.-]{1,64}|urn:(?:uuid|oid):[^#]+")
# Reference.type is optional, and may be written in full.
_PATIENT_TYPES = (None, "Patient", "http://hl7.org/fhir/StructureDefinition/Patient")

# mg/dL -> mmol/L is 10 / molar mass (g/mol). Urea nitrogen counts only the two N
# atoms, so the same mg/dL number means 2.14 times more urea than whole-molecule urea.
# Factors are exact fractions, so a value on a cut-off stays on it (42.0392 mg/dL urea is 7 mmol/L).
UREA_NITROGEN_MG_DL = Fraction(10_000, 28_014)
UREA_MG_DL = Fraction(10_000, 60_056)


@dataclass(frozen=True)
class Reading:
    """A clinician-entered finding that has no safe Observation mapping."""

    value: bool
    observed_at: datetime
    source: str


@dataclass(frozen=True)
class _Input:
    codes: Mapping[str, Mapping[str, int | Fraction]]  # LOINC code -> {UCUM code: factor}
    low: float
    high: float
    positive: bool = False
    integer: bool = False
    synonyms: bool = False  # the codes name one measurement, so an Observation may carry several


# Ranges match the request models in app/main.py (checked by a test).
_INPUTS: dict[str, _Input] = {
    "resp_rate": _Input({"9279-1": {"/min": 1, "{breaths}/min": 1}}, 0, 100),
    "sbp": _Input({"8480-6": {"mm[Hg]": 1}}, 30, 300),
    "dbp": _Input({"8462-4": {"mm[Hg]": 1}}, 10, 200),
    "pulse": _Input({"8867-4": {"/min": 1, "{beats}/min": 1}}, 0, 300),
    # FHIR R4 requires 2708-6 on every SpO2 vital sign and allows 59408-5 beside it.
    "spo2": _Input({"59408-5": {"%": 1}, "2708-6": {"%": 1}}, 0, 100, synonyms=True),
    # Not [degF]: the converted value rarely has one decimal place, and NEWS2 has no rounding rule.
    "temperature_c": _Input({"8310-5": {"Cel": 1}}, 20, 45),
    "gcs": _Input({"9269-2": {"{score}": 1, "1": 1}}, 3, 15, integer=True),
    "urea_mmol_l": _Input(
        {
            "22664-7": {"mmol/L": 1},  # urea, molar
            "14937-7": {"mmol/L": 1},  # urea nitrogen, molar: one N2 unit per urea
            "3091-6": {"mg/dL": UREA_MG_DL},
            "3094-0": {"mg/dL": UREA_NITROGEN_MG_DL},
        },
        0,
        100,
    ),
    "weight_kg": _Input(
        {"29463-7": {"kg": 1, "g": Fraction(1, 1000), "[lb_av]": Fraction(45_359_237, 100_000_000)}},
        0,
        500,
        positive=True,
    ),
    "height_cm": _Input({"8302-2": {"cm": 1, "m": 100, "[in_i]": Fraction(254, 100)}}, 30, 250),
}
_INPUT_FOR_CODE = {code: name for name, spec in _INPUTS.items() for code in spec.codes}

# SNOMED CT codes from the UK Core value sets UKCore-ACVPU and UKCore-InspiredOxygen.
ACVPU = "1104441000000107"
_ACVPU_ANSWERS = {
    "248234008": "alert",
    "130987000": "confusion",  # "Acute confusion", i.e. new
    "300202002": "voice",
    "450847001": "pain",
    "422768004": "unresponsive",
}
# The code itself is the finding; these Observations have no value.
_ON_OXYGEN = {"722742002": False, "371825009": True}
_CODED_INPUTS = ("consciousness", "on_oxygen")
# What a value must satisfy to agree with a skipped quantity, by Quantity.comparator.
_AGREES = {None: operator.eq, "<": operator.lt, "<=": operator.le, ">=": operator.ge, ">": operator.gt}
# datetime holds microseconds, and fromisoformat drops any digits after them.
_BELOW_MICROSECOND = re.compile(r"[.,]\d{6}(\d+)")


@dataclass(frozen=True, order=True)
class _Moment:
    """A time that compares exactly, however many digits its seconds have."""

    start: datetime  # cut off after the microsecond
    beyond: Fraction = Fraction(0)  # the digits after that, as a fraction of a microsecond
    shown: Optional[datetime] = None  # rounded up, for output; None if exact

    def isoformat(self) -> str:
        return (self.shown or self.start).isoformat()


_EARLIEST, _LATEST = (_Moment(limit.replace(tzinfo=timezone.utc)) for limit in (datetime.min, datetime.max))


class _Unusable(Exception):
    """An observation that must not be scored; the message is a reason code."""


def _dicts(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _codes(concept: Any, system: str) -> set[str]:
    codings = _dicts(concept.get("coding")) if isinstance(concept, dict) else []
    return {c["code"] for c in codings if c.get("system") == system and isinstance(c.get("code"), str)}


def _names_server(full_url: Any) -> bool:
    return isinstance(full_url, str) and "://" in full_url  # not "urn:uuid:..."


def _resolve(reference: str, full_url: Any) -> str:
    """Make a relative reference absolute, using the server its own entry came from.

    https://hl7.org/fhir/R4/bundle.html#references. It stays relative if the entry
    names no server.
    """
    if not _RELATIVE.fullmatch(reference) or not _names_server(full_url):
        return reference
    base = _RESTFUL_URL.fullmatch(full_url)
    if not base:  # e.g. ".../Observation/1/_history/2": there is a server, but this is not how to name it
        raise _Unusable("unsupported_subject")
    return f"{base[1]}/{reference}"


def _aware(value: Any) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _parse_time(value: Any, reason: str) -> _Moment:
    """Parse a FHIR dateTime/instant. Date-only values cannot be checked for freshness.

    Digits below a microsecond are kept, because they can decide which of two times is later.
    """
    try:
        parsed = datetime.fromisoformat(value)
        dropped = _BELOW_MICROSECOND.search(value)
        beyond = Fraction(f"0.{dropped[1]}") if dropped else Fraction(0)
        shown = parsed + timedelta(microseconds=1) if beyond else None
    except (TypeError, ValueError, OverflowError):
        raise _Unusable(reason) from None
    if not _aware(parsed):
        raise _Unusable(reason)
    return _Moment(parsed, beyond, shown)


def _observed_at(obs: dict, as_of: _Moment) -> _Moment:
    observed = _parse_time(obs.get("effectiveDateTime") or obs.get("effectiveInstant"), "no_exact_observation_time")
    issued = observed if obs.get("issued") is None else _parse_time(obs["issued"], "invalid_issued_time")
    # One of the two times is wrong, and which one is not known, so neither can show freshness.
    if issued < observed:
        raise _Unusable("issued_before_observed")
    if observed > as_of:
        raise _Unusable("observed_after_as_of")
    # A lab drawn before as_of but released after it was not known at as_of.
    if issued > as_of:
        raise _Unusable("issued_after_as_of")
    return observed


def _possible_times(obs: dict) -> tuple[_Moment, _Moment]:
    """Return the earliest and latest moment at which a skipped observation can have been made.

    They are equal if its time is exact. A period counts from its end, when its result is complete.
    """
    period = obs.get("effectivePeriod")
    end = period.get("end") if isinstance(period, dict) else None
    given = obs.get("effectiveDateTime") or obs.get("effectiveInstant") or end
    try:
        exact_time = _parse_time(given, "")
        return exact_time, exact_time
    except _Unusable:
        pass
    try:
        # A date without a time zone: local time is between UTC-12 and UTC+14.
        midnight = datetime.combine(date.fromisoformat(given[:10]), time(), timezone.utc)
        return _Moment(midnight - timedelta(hours=14)), _Moment(midnight + timedelta(hours=36))
    except (TypeError, ValueError, OverflowError):
        return _EARLIEST, _LATEST


def _stated_quantity(name: str, codes: set[str], element: dict) -> tuple[str, dict]:
    """Return the LOINC code and the Quantity of an element that gives this input a value."""
    spec = _INPUTS[name]
    if len(codes) != 1 and not (spec.synonyms and codes <= spec.codes.keys()):
        raise _Unusable("ambiguous_code")
    code = next(c for c in spec.codes if c in codes)
    if codes == {"2708-6"} and "vital-signs" not in _categories(element):
        raise _Unusable("not_pulse_oximetry")  # also the code for a blood gas result
    quantity = element.get("valueQuantity")
    if element.get("dataAbsentReason") is not None or not isinstance(quantity, dict):
        raise _Unusable("no_value")
    return code, quantity


def _convert(factors: Mapping[str, int | Fraction], quantity: dict) -> tuple[float, float]:
    """Return the number as given and in the score's unit, ignoring any comparator."""
    raw = quantity.get("value")
    if isinstance(raw, bool) or not isinstance(raw, (Real, Decimal)):
        raise _Unusable("no_value")
    unit = quantity.get("code")
    if quantity.get("system") != UCUM or not isinstance(unit, str) or unit not in factors:
        raise _Unusable("unsupported_unit")
    try:
        given = float(raw)
        value = float(exact(given) * factors[unit]) if math.isfinite(given) else given
    except OverflowError:
        raise _Unusable("out_of_range") from None
    # Scores use floats. A Decimal that a float cannot hold could be rounded onto a cut-off:
    # 7.0000000000000001 mmol/L of urea is above 7, but as a float it is 7.
    if isinstance(raw, Decimal) and math.isfinite(given) and Decimal(str(given)) != raw:
        raise _Unusable("too_many_digits")
    return given, value


def _quantity(name: str, codes: set[str], element: dict) -> tuple[float, dict]:
    """Return the value in the score's unit, plus the original value and unit."""
    spec = _INPUTS[name]
    code, quantity = _stated_quantity(name, codes, element)
    if quantity.get("comparator") is not None:
        raise _Unusable("inexact_value")
    given, value = _convert(spec.codes[code], quantity)
    # The range comparison is also False for NaN and infinity.
    if not spec.low <= value <= spec.high or (spec.positive and value == 0):
        raise _Unusable("out_of_range")
    if spec.integer and not value.is_integer():
        raise _Unusable("out_of_range")
    return value, {"value": given, "unit": quantity["code"], "loinc": code}


def _categories(obs: dict) -> set[str]:
    return {code for concept in _dicts(obs.get("category")) for code in _codes(concept, OBSERVATION_CATEGORY)}


def _finding(name: str, codes: set[str], obs: dict) -> tuple[str | bool, dict]:
    """Return a coded NEWS2 finding, plus the SNOMED CT code it came from."""
    if obs.get("dataAbsentReason") is not None:
        raise _Unusable("no_value")
    if name == "on_oxygen":
        # A value could negate or qualify the code, e.g. "Patient on oxygen" = false.
        if any(key.startswith("value") and obs[key] is not None for key in obs):
            raise _Unusable("unexpected_value")
        answers, given = _ON_OXYGEN, codes
        if len(given) != 1:
            raise _Unusable("ambiguous_code")
    else:
        if obs.get("valueCodeableConcept") is None:
            raise _Unusable("no_value")
        answers = _ACVPU_ANSWERS
        given = _codes(obs["valueCodeableConcept"], SNOMED) & answers.keys()
        if len(given) != 1:
            raise _Unusable("ambiguous_value" if given else "unsupported_value")
    (code,) = given
    return answers[code], {"system": SNOMED, "code": code}


def _contradicts(name: str, codes: set[str], element: dict, value: Any) -> bool:
    """Whether a skipped element states something that cannot be true if `value` is.

    False if it states nothing that can be compared, e.g. it has no value or an unknown unit.
    """
    if name in _CODED_INPUTS:
        if element.get("dataAbsentReason") is not None:
            return False
        if name == "on_oxygen":
            return any(_ON_OXYGEN[code] != value for code in codes)
        stated = _codes(element.get("valueCodeableConcept"), SNOMED) & _ACVPU_ANSWERS.keys()
        return any(_ACVPU_ANSWERS[code] != value for code in stated)
    try:
        code, quantity = _stated_quantity(name, codes, element)
        _, stated_value = _convert(_INPUTS[name].codes[code], quantity)
    except _Unusable as exc:
        # These two are numbers that no usable reading can equal.
        return str(exc) in ("out_of_range", "too_many_digits")
    comparator = quantity.get("comparator")
    if math.isnan(stated_value) or not (comparator is None or isinstance(comparator, str)):
        return False
    agrees = _AGREES.get(comparator)
    return agrees is not None and not agrees(value, stated_value)


def _measurements(obs: dict) -> list[tuple[str, set[str], dict]]:
    """List (input name, matching codes, element holding the value) in an Observation."""
    codes = _codes(obs.get("code"), LOINC)
    elements = [(codes, obs)]
    if BP_PANEL in codes:
        elements += [(_codes(c.get("code"), LOINC), c) for c in _dicts(obs.get("component"))]
        # The FHIR profile requires both pressures. One that is left out was not obtained, just like one
        # with a dataAbsentReason, so it gets an element without a value instead of going unnoticed.
        stated = set().union(*(element_codes for element_codes, _ in elements))
        elements += [({code}, {}) for name in ("sbp", "dbp") for code in _INPUTS[name].codes if code not in stated]
    found = []
    for element_codes, element in elements:
        known = element_codes & _INPUT_FOR_CODE.keys()
        for name in sorted({_INPUT_FOR_CODE[c] for c in known}):
            found.append((name, known, element))
    snomed = _codes(obs.get("code"), SNOMED)
    if ACVPU in snomed:
        found.append(("consciousness", {ACVPU}, obs))
    if oxygen := snomed & _ON_OXYGEN.keys():
        found.append(("on_oxygen", oxygen, obs))
    return found


@dataclass(frozen=True)
class _Skipped:
    """A reading that was skipped, but not withdrawn, and was known at as_of."""

    earliest: _Moment  # when it can have been made
    latest: _Moment
    codes: set[str]
    element: Optional[dict]  # None if its value must not be compared with a usable reading


class _Chart:
    """One patient's usable measurements at `as_of`."""

    def __init__(self, bundle: Mapping[str, Any], as_of: datetime):
        if not _aware(as_of):
            raise ValueError("as_of must be a timezone-aware datetime")
        if not isinstance(bundle, Mapping) or bundle.get("resourceType") != "Bundle":
            raise ValueError("a FHIR Bundle is required")
        if bundle.get("type") not in BUNDLE_TYPES:
            raise ValueError(f"Bundle.type must be one of {sorted(BUNDLE_TYPES)}")
        if any(link.get("relation") in OTHER_PAGES for link in _dicts(bundle.get("link"))):
            raise ValueError("Bundle has further pages; merge every page before scoring")
        self.as_of = as_of
        # In UTC, because Python never treats a time in the hour that repeats when clocks go back
        # as equal to the same instant in another zone.
        self._now = _Moment(as_of.astimezone(timezone.utc))
        self.readings: dict[str, list[dict]] = {name: [] for name in (*_INPUTS, *_CODED_INPUTS)}
        self.issues: list[dict] = []
        self._skipped: dict[str, list[_Skipped]] = {name: [] for name in self.readings}
        self._subjects: set[str] = set()
        self._patients: list[tuple[Any, dict]] = []

        for index, entry in enumerate(_dicts(bundle.get("entry"))):
            resource = entry.get("resource")
            if not isinstance(resource, dict):
                continue
            if resource.get("resourceType") == "Patient":
                self._patients.append((entry.get("fullUrl"), resource))
            elif resource.get("resourceType") == "Observation":
                has_id = isinstance(resource.get("id"), str)
                source = f"Observation/{resource['id']}" if has_id else f"entry[{index}]"
                self._add(resource, source, entry.get("fullUrl"))
        self._check_one_patient()

    def _add(self, obs: dict, source: str, full_url: Any) -> None:
        for name, codes, element in _measurements(obs):
            try:
                if obs.get("status") not in USABLE_STATUSES:
                    raise _Unusable("status_not_final")
                subject = obs.get("subject")
                reference = subject.get("reference") if isinstance(subject, dict) else None
                if not isinstance(reference, str) or not reference:
                    raise _Unusable("no_subject")
                if not _PATIENT_REFERENCE.fullmatch(reference) or subject.get("type") not in _PATIENT_TYPES:
                    raise _Unusable("unsupported_subject")
                self._subjects.add(_resolve(reference, full_url))
                # What was measured when it is not the subject, e.g. a fetus in the mother's record.
                if obs.get("focus"):
                    raise _Unusable("unsupported_focus")
                if obs.get("modifierExtension") or element.get("modifierExtension"):
                    raise _Unusable("unknown_modifier_extension")
                observed = _observed_at(obs, self._now)
                read = _finding if name in _CODED_INPUTS else _quantity
                value, original = read(name, codes, element)
            except _Unusable as exc:
                self._skip(name, codes, element, obs, source, str(exc))
            else:
                self.readings[name].append(
                    {"value": value, "observed_at": observed, "source": source, "original": original}
                )

    def _skip(self, name: str, codes: set[str], element: dict, obs: dict, source: str, reason: str) -> None:
        earliest, latest = _possible_times(obs)
        observed_at = earliest.isoformat() if earliest == latest else None
        self.issues.append({"input": name, "source": source, "reason": reason, "observed_at": observed_at})
        if obs.get("status") in WITHDRAWN_STATUSES:
            return
        try:
            issued = _parse_time(obs.get("issued"), "")
        except _Unusable:
            issued = None
        # Not known at as_of, so it must not affect a score for that time. If it was issued by then
        # it was known, even if its observation time is wrongly in the future.
        if (earliest if issued is None else issued) > self._now:
            return
        # A result cannot be issued before it was observed, which limits an inexact time.
        if issued is not None:
            latest = min(latest, issued)
        # These may rightly differ from a reading at the same time: an interim result from the final
        # one, something other than the patient (focus), and a value for a whole period.
        comparable = not (obs.get("status") in INTERIM_STATUSES or obs.get("focus") or obs.get("effectivePeriod"))
        self._skipped[name].append(_Skipped(earliest, latest, codes, element if comparable else None))

    def _check_one_patient(self) -> None:
        # Messages omit the references: they can identify a patient.
        if len(self._subjects) > 1 or len(self._patients) > 1:
            raise ValueError("Bundle mixes more than one patient")
        # "urn:uuid:..." does not say what it names: it could be a Group, which is several people.
        if not self._patients and any(reference.startswith("urn:") for reference in self._subjects):
            raise ValueError("Observation subject is not shown to be a Patient; include the Patient in the Bundle")
        if self._subjects and self._patients:
            (reference,), ((full_url, patient),) = self._subjects, self._patients
            # Without an id, only the fullUrl says who this is: "Patient/None" is somebody else.
            known_as = {full_url}
            if isinstance(patient.get("id"), str):
                by_id = f"Patient/{patient['id']}"
                if not _names_server(full_url):
                    known_as.add(by_id)
                # FHIR requires the two to agree. If they do not, which one is right is not known.
                elif not full_url.endswith(f"/{by_id}"):
                    raise ValueError("Patient.id does not agree with the fullUrl of its entry")
                # Still relative, so the Observation may be from another server, about another person.
                elif reference == by_id:
                    raise ValueError(
                        "Observation subject may be on another server than the Patient; "
                        "give the Observation entry its RESTful fullUrl"
                    )
            # Ids are unique only within a server, so an absolute reference must equal
            # the Patient's fullUrl. A matching id on another server is another person.
            if reference not in known_as:
                raise ValueError("Observation subject does not match the Patient in the Bundle")

    def latest(self, name: str, max_age: timedelta) -> dict | str:
        """Return the newest usable reading, or the reason there is none.

        It is not returned if a skipped reading is, or may be, newer: the patient may have
        changed since. "<80%" five minutes ago must not become the 97% of an hour ago.
        """
        readings = self.readings[name]
        if not readings:
            return "unusable" if any(i["input"] == name for i in self.issues) else "not_found"
        newest = max(r["observed_at"] for r in readings)
        if self._now.start - newest.start > max_age:
            return "stale"
        tied = [r for r in readings if r["observed_at"] == newest]
        # Exact: nearly equal values can fall on opposite sides of a score threshold.
        values = {r["value"] for r in tied}
        if len(values) > 1:
            return "conflicting"
        (value,) = values
        skipped = self._skipped[name]
        # Skipping ">30" does not make a "20" from the same moment right.
        if any(
            s.element is not None
            and s.earliest == newest >= s.latest
            and _contradicts(name, s.codes, s.element, value)
            for s in skipped
        ):
            return "conflicting"
        if any(s.earliest > newest for s in skipped):
            return "newer_reading_unusable"
        if any(s.latest > newest for s in skipped):
            return "skipped_reading_time_unknown"
        return tied[0]

    def age(self) -> dict | str:
        """Return age in completed years at as_of; needs a full Patient.birthDate."""
        if not self._patients:
            return "not_found"
        ((_, patient),) = self._patients  # more than one was refused
        if patient.get("birthDate") is None:
            return "not_found"
        try:
            born = date.fromisoformat(patient["birthDate"])
        except (TypeError, ValueError):  # FHIR allows YYYY and YYYY-MM
            return "unusable"
        today = self.as_of.date()
        years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        if patient.get("modifierExtension") or not 0 <= years <= 130:
            return "unusable"
        return {"value": years, "observed_at": None, "source": "Patient.birthDate", "original": None}


def _reading(reading: Optional[Reading], as_of: datetime, max_age: timedelta) -> dict | str:
    if reading is None:
        return "not_found"
    if not isinstance(reading.value, bool) or not reading.source or not _aware(reading.observed_at):
        return "unusable"
    # Two datetimes that share a ZoneInfo are compared by wall clock, which is wrong for the hour
    # that repeats when clocks go back. FHIR times have fixed offsets, so only this one needs it.
    age = as_of.astimezone(timezone.utc) - reading.observed_at.astimezone(timezone.utc)
    if age < timedelta(0):
        return "unusable"
    if age > max_age:
        return "stale"
    return {"value": reading.value, "observed_at": reading.observed_at, "source": reading.source, "original": None}


def _check_max_age(max_age: Mapping[str, timedelta], names: tuple[str, ...]) -> None:
    for name in names:
        limit = max_age.get(name)
        if not isinstance(limit, timedelta) or limit < timedelta(0):
            raise ValueError(f"max_age needs a non-negative timedelta for {name!r}")


def _finish(chart: _Chart, found: dict[str, dict | str], score: Callable[[dict[str, Any]], dict]) -> dict:
    inputs = {name: item for name, item in found.items() if isinstance(item, dict)}
    missing = [{"input": name, "reason": item} for name, item in found.items() if isinstance(item, str)]
    return {
        "status": "incomplete" if missing else "complete",
        "result": None if missing else score({name: item["value"] for name, item in inputs.items()}),
        "as_of": chart.as_of.isoformat(),
        "inputs": {
            name: {**item, "observed_at": item["observed_at"].isoformat() if item["observed_at"] else None}
            for name, item in inputs.items()
        },
        "missing": missing,
        "issues": [issue for issue in chart.issues if issue["input"] in found],
    }


def _on_news2_chart(name: str, item: dict | str) -> dict | str:
    """Refuse a value between two chart bands, using the check that news2() itself applies.

    This looks at the chosen reading only. Skipping to an older reading would hide a
    genuine newer measurement, which is worse than giving no score.
    """
    if isinstance(item, dict):
        try:
            (scores._tenths if name == "temperature_c" else scores._whole)(name, item["value"])
        except ValueError:
            return "between_chart_bands"
    return item


def news2_from_bundle(
    bundle: Mapping[str, Any],
    *,
    as_of: datetime,
    max_age: Mapping[str, timedelta],
    spo2_scale: Optional[int],
) -> dict:
    """NEWS2 from six vital signs and whether the patient is on oxygen.

    Royal College of Physicians. National Early Warning Score (NEWS) 2. London: RCP, 2017.
    ISBN 978-1-86016-682-2.

    `spo2_scale` must always be stated, and is never inferred from the readings: 2 only if a
    competent clinical decision maker has prescribed the 88-92% target for confirmed
    hypercapnic respiratory failure, otherwise 1. Pass None if nobody has decided; the score
    is then incomplete.
    `max_age` needs resp_rate, spo2, on_oxygen, sbp, pulse, consciousness and temperature_c.

    No score is given if Patient.birthDate shows an age under 16 or cannot be read. If there
    is no birth date, the caller must check age, and must always check for pregnancy.
    """
    if spo2_scale is not None and (isinstance(spo2_scale, bool) or spo2_scale not in (1, 2)):
        raise ValueError("spo2_scale must be 1, 2 or None")
    vitals = ("resp_rate", "spo2", "sbp", "pulse", "temperature_c")
    _check_max_age(max_age, (*vitals, *_CODED_INPUTS))
    chart = _Chart(bundle, as_of)
    found = {name: _on_news2_chart(name, chart.latest(name, max_age[name])) for name in vitals}
    found |= {name: chart.latest(name, max_age[name]) for name in _CODED_INPUTS}
    found["spo2_scale"] = (
        "not_found"
        if spo2_scale is None
        else {"value": spo2_scale, "observed_at": None, "source": "caller", "original": None}
    )
    age = chart.age()
    if age != "not_found":
        found["age"] = "under_16" if isinstance(age, dict) and age["value"] < 16 else age
    return _finish(chart, found, lambda v: scores.news2(**{k: x for k, x in v.items() if k != "age"}))


def qsofa_from_bundle(bundle: Mapping[str, Any], *, as_of: datetime, max_age: Mapping[str, timedelta]) -> dict:
    """qSOFA from respiratory rate, systolic BP and total GCS (altered if below 15).

    https://doi.org/10.1001/jama.2016.0287
    https://doi.org/10.1001/jama.2016.0288

    `max_age` sets the oldest acceptable reading for each of resp_rate, sbp and gcs.
    There is no default: the limit is a local clinical decision.
    """
    names = ("resp_rate", "sbp", "gcs")
    _check_max_age(max_age, names)
    chart = _Chart(bundle, as_of)
    return _finish(
        chart,
        {name: chart.latest(name, max_age[name]) for name in names},
        lambda v: scores.qsofa(resp_rate=v["resp_rate"], altered_mentation=v["gcs"] < 15, sbp=v["sbp"]),
    )


def curb65_from_bundle(
    bundle: Mapping[str, Any],
    *,
    as_of: datetime,
    max_age: Mapping[str, timedelta],
    confusion: Optional[Reading] = None,
) -> dict:
    """CURB-65 from respiratory rate, BP, urea and Patient.birthDate.

    https://doi.org/10.1136/thorax.58.5.377

    Confusion is defined by a mental test score or disorientation, not by GCS, so it
    is never inferred: pass it as a `Reading`, or the score is incomplete.
    It is also incomplete if the chosen systolic is not above the chosen diastolic.
    `max_age` needs resp_rate, sbp, dbp, urea_mmol_l and confusion.
    """
    names = ("resp_rate", "sbp", "dbp", "urea_mmol_l")
    _check_max_age(max_age, (*names, "confusion"))
    chart = _Chart(bundle, as_of)
    found: dict[str, dict | str] = {name: chart.latest(name, max_age[name]) for name in names}
    sbp, dbp = found["sbp"], found["dbp"]
    if isinstance(sbp, dict) and isinstance(dbp, dict) and not pressures_possible(sbp["value"], dbp["value"]):
        # Both are named, because which one is wrong is not known. As with a value between chart
        # bands, an older pair is not used instead: that would hide the newest reading.
        found["sbp"] = found["dbp"] = "sbp_not_above_dbp"
    found["age"] = chart.age()
    found["confusion"] = _reading(confusion, as_of, max_age["confusion"])
    return _finish(chart, found, lambda v: scores.curb65(**v))


def bmi_from_bundle(bundle: Mapping[str, Any], *, as_of: datetime, max_age: Mapping[str, timedelta]) -> dict:
    """BMI from body weight and height. `max_age` needs weight_kg and height_cm."""
    names = ("weight_kg", "height_cm")
    _check_max_age(max_age, names)
    chart = _Chart(bundle, as_of)
    return _finish(chart, {name: chart.latest(name, max_age[name]) for name in names}, lambda v: scores.bmi(**v))
