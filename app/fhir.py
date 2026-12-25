"""Score inputs from a FHIR R4 Bundle, with explicit missingness and freshness.

`qsofa_from_bundle`, `curb65_from_bundle` and `bmi_from_bundle` read LOINC-coded
Observations for ONE patient and return either a complete score or
`{"status": "incomplete", "result": None, ...}` naming each input that could not be
used. Values are never imputed. Pure functions: no I/O, no storage.

Mapping, unit conversions, exclusion rules and sources: docs/fhir.md.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from numbers import Real
from typing import Any, Optional

from . import scores

LOINC = "http://loinc.org"
UCUM = "http://unitsofmeasure.org"
BP_PANEL = "85354-9"
USABLE_STATUSES = frozenset({"final", "amended", "corrected"})
# Not "history" (contains superseded versions) or request/response bundles.
BUNDLE_TYPES = frozenset({"searchset", "collection", "document"})
# FHIR servers use both "previous" and "prev" for the page before this one.
OTHER_PAGES = frozenset({"next", "previous", "prev"})
_RELATIVE = re.compile(r"[A-Za-z]+/[A-Za-z0-9.-]{1,64}")
_RESTFUL_URL = re.compile(rf"(https?://.+)/{_RELATIVE.pattern}")
# The only references that name one patient outside their own resource. "#p" is local
# to one Observation, so the same text in two Observations can mean two people.
_PATIENT_REFERENCE = re.compile(r"(?:https?://[^#]+/)?Patient/[A-Za-z0-9.-]{1,64}|urn:(?:uuid|oid):[^#]+")

# mg/dL -> mmol/L is 10 / molar mass (g/mol). Urea nitrogen counts only the two N
# atoms, so the same mg/dL number means 2.14 times more urea than whole-molecule urea.
UREA_NITROGEN_MG_DL = 10 / 28.014
UREA_MG_DL = 10 / 60.056


@dataclass(frozen=True)
class Reading:
    """A clinician-entered finding that has no safe Observation mapping."""

    value: bool
    observed_at: datetime
    source: str


@dataclass(frozen=True)
class _Input:
    codes: Mapping[str, Mapping[str, float]]  # LOINC code -> {UCUM code: factor}
    low: float
    high: float
    positive: bool = False
    integer: bool = False


# Ranges match the request models in app/main.py (checked by a test).
_INPUTS: dict[str, _Input] = {
    "resp_rate": _Input({"9279-1": {"/min": 1, "{breaths}/min": 1}}, 0, 100),
    "sbp": _Input({"8480-6": {"mm[Hg]": 1}}, 30, 300),
    "dbp": _Input({"8462-4": {"mm[Hg]": 1}}, 10, 200),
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
    "weight_kg": _Input({"29463-7": {"kg": 1, "g": 0.001, "[lb_av]": 0.45359237}}, 0, 500, positive=True),
    "height_cm": _Input({"8302-2": {"cm": 1, "m": 100, "[in_i]": 2.54}}, 30, 250),
}
_INPUT_FOR_CODE = {code: name for name, spec in _INPUTS.items() for code in spec.codes}


class _Unusable(Exception):
    """An observation that must not be scored; the message is a reason code."""


def _dicts(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _loinc_codes(element: dict) -> set[str]:
    concept = element.get("code")
    codings = _dicts(concept.get("coding")) if isinstance(concept, dict) else []
    return {c["code"] for c in codings if c.get("system") == LOINC and isinstance(c.get("code"), str)}


def _resolve(reference: str, full_url: Any) -> str:
    """Make a relative reference absolute, using the server its own entry came from.

    https://hl7.org/fhir/R4/bundle.html#references. It stays relative if the entry
    has no RESTful fullUrl, because the server is then unknown.
    """
    base = _RESTFUL_URL.fullmatch(full_url) if isinstance(full_url, str) else None
    return f"{base[1]}/{reference}" if base and _RELATIVE.fullmatch(reference) else reference


def _aware(value: Any) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _parse_time(value: Any, reason: str) -> datetime:
    """Parse a FHIR dateTime/instant. Date-only values cannot be checked for freshness."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _Unusable(reason) from None
    if not _aware(parsed):
        raise _Unusable(reason)
    return parsed


def _observed_at(obs: dict, as_of: datetime) -> datetime:
    observed = _parse_time(obs.get("effectiveDateTime") or obs.get("effectiveInstant"), "no_exact_observation_time")
    if observed > as_of:
        raise _Unusable("observed_after_as_of")
    # A lab drawn before as_of but released after it was not known at as_of.
    if obs.get("issued") is not None and _parse_time(obs["issued"], "invalid_issued_time") > as_of:
        raise _Unusable("issued_after_as_of")
    return observed


def _quantity(name: str, code: str, element: dict) -> tuple[float, dict]:
    """Return the value in the score's unit, plus the original value and unit."""
    quantity = element.get("valueQuantity")
    if element.get("dataAbsentReason") is not None or not isinstance(quantity, dict):
        raise _Unusable("no_value")
    if quantity.get("comparator") is not None:
        raise _Unusable("inexact_value")
    raw = quantity.get("value")
    if isinstance(raw, bool) or not isinstance(raw, (Real, Decimal)):
        raise _Unusable("no_value")
    spec, unit = _INPUTS[name], quantity.get("code")
    factors = spec.codes[code]
    if quantity.get("system") != UCUM or not isinstance(unit, str) or unit not in factors:
        raise _Unusable("unsupported_unit")
    try:
        value = float(raw) * factors[unit]
    except OverflowError:
        raise _Unusable("out_of_range") from None
    if not (math.isfinite(value) and spec.low <= value <= spec.high) or (spec.positive and value == 0):
        raise _Unusable("out_of_range")
    if spec.integer and not value.is_integer():
        raise _Unusable("out_of_range")
    return value, {"value": float(raw), "unit": unit, "loinc": code}


def _measurements(obs: dict) -> list[tuple[str, set[str], dict]]:
    """List (input name, matching codes, element holding the value) in an Observation."""
    codes = _loinc_codes(obs)
    elements = [(codes, obs)]
    if BP_PANEL in codes:
        elements += [(_loinc_codes(c), c) for c in _dicts(obs.get("component"))]
    found = []
    for element_codes, element in elements:
        known = element_codes & _INPUT_FOR_CODE.keys()
        for name in sorted({_INPUT_FOR_CODE[c] for c in known}):
            found.append((name, known, element))
    return found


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
        self.readings: dict[str, list[dict]] = {name: [] for name in _INPUTS}
        self.issues: list[dict] = []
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
                if not _PATIENT_REFERENCE.fullmatch(reference):
                    raise _Unusable("unsupported_subject")
                self._subjects.add(_resolve(reference, full_url))
                if obs.get("modifierExtension") or element.get("modifierExtension"):
                    raise _Unusable("unknown_modifier_extension")
                if len(codes) != 1:
                    raise _Unusable("ambiguous_code")
                observed = _observed_at(obs, self.as_of)
                value, original = _quantity(name, next(iter(codes)), element)
            except _Unusable as exc:
                self.issues.append({"input": name, "source": source, "reason": str(exc)})
            else:
                self.readings[name].append(
                    {"value": value, "observed_at": observed, "source": source, "original": original}
                )

    def _check_one_patient(self) -> None:
        # Messages omit the references: they can identify a patient.
        if len(self._subjects) > 1 or len(self._patients) > 1:
            raise ValueError("Bundle mixes more than one patient")
        if self._subjects and self._patients:
            (reference,), ((full_url, patient),) = self._subjects, self._patients
            # Ids are unique only within a server, so an absolute reference must equal
            # the Patient's fullUrl. A matching id on another server is another person.
            if reference not in (full_url, f"Patient/{patient.get('id')}"):
                raise ValueError("Observation subject does not match the Patient in the Bundle")

    def latest(self, name: str, max_age: timedelta) -> dict | str:
        """Return the newest usable reading, or the reason there is none."""
        readings = self.readings[name]
        if not readings:
            return "unusable" if any(i["input"] == name for i in self.issues) else "not_found"
        newest = max(r["observed_at"] for r in readings)
        if self.as_of - newest > max_age:
            return "stale"
        tied = [r for r in readings if r["observed_at"] == newest]
        # Exact: nearly equal values can fall on opposite sides of a score threshold.
        if any(r["value"] != tied[0]["value"] for r in tied):
            return "conflicting"
        return tied[0]

    def age(self) -> dict | str:
        """Return age in completed years at as_of; needs a full Patient.birthDate."""
        if not self._patients:
            return "not_found"
        patient = self._patients[0][1]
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
    if reading.observed_at > as_of:
        return "unusable"
    if as_of - reading.observed_at > max_age:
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
    `max_age` needs resp_rate, sbp, dbp, urea_mmol_l and confusion.
    """
    names = ("resp_rate", "sbp", "dbp", "urea_mmol_l")
    _check_max_age(max_age, (*names, "confusion"))
    chart = _Chart(bundle, as_of)
    found: dict[str, dict | str] = {name: chart.latest(name, max_age[name]) for name in names}
    found["age"] = chart.age()
    found["confusion"] = _reading(confusion, as_of, max_age["confusion"])
    return _finish(chart, found, lambda v: scores.curb65(**v))


def bmi_from_bundle(bundle: Mapping[str, Any], *, as_of: datetime, max_age: Mapping[str, timedelta]) -> dict:
    """BMI from body weight and height. `max_age` needs weight_kg and height_cm."""
    names = ("weight_kg", "height_cm")
    _check_max_age(max_age, names)
    chart = _Chart(bundle, as_of)
    return _finish(chart, {name: chart.latest(name, max_age[name]) for name in names}, lambda v: scores.bmi(**v))
