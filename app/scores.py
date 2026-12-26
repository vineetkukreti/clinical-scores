"""Published bedside scores. Pure functions: no I/O, no storage.

Missing or unusable inputs raise InvalidInputError; they are never imputed.
Thresholds and citations are documented in docs/scores.md.
"""

from __future__ import annotations

from .inputs import InvalidInputError, exact, flag, number, pressures_possible


def curb65(
    confusion: bool,
    urea_mmol_l: float,
    resp_rate: float,
    sbp: float,
    dbp: float,
    age: float,
) -> dict:
    """CURB-65 pneumonia severity (Lim et al., Thorax 2003).

    https://doi.org/10.1136/thorax.58.5.377

    Raises InvalidInputError if systolic is not above diastolic. The values are never swapped,
    because which of the two was mistyped is not known.
    """
    confusion = flag("confusion", confusion)
    urea_mmol_l = number("urea_mmol_l", urea_mmol_l)
    resp_rate = number("resp_rate", resp_rate)
    sbp = number("sbp", sbp)
    dbp = number("dbp", dbp)
    if not pressures_possible(sbp, dbp):
        raise InvalidInputError("sbp", "must be higher than dbp; check both values, they may have been swapped")
    age = number("age", age)
    criteria = {
        "confusion": confusion,
        "urea_over_7": urea_mmol_l > 7,
        "resp_rate_30_or_more": resp_rate >= 30,
        "low_blood_pressure": sbp < 90 or dbp <= 60,
        "age_65_or_more": age >= 65,
    }
    score = sum(criteria.values())
    if score <= 1:
        tier, hint = "low", "Consider home treatment"
    elif score == 2:
        tier, hint = "moderate", "Consider short inpatient stay or hospital-supervised care"
    else:
        tier, hint = "high", "Manage as severe pneumonia; consider critical care review"
    return {"score": score, "max_score": 5, "tier": tier, "hint": hint, "criteria": criteria}


def qsofa(resp_rate: float, altered_mentation: bool, sbp: float) -> dict:
    """qSOFA sepsis screen (Singer et al., JAMA 2016; Seymour et al., JAMA 2016).

    https://doi.org/10.1001/jama.2016.0287
    https://doi.org/10.1001/jama.2016.0288
    """
    resp_rate = number("resp_rate", resp_rate)
    altered_mentation = flag("altered_mentation", altered_mentation)
    sbp = number("sbp", sbp)
    criteria = {
        "resp_rate_22_or_more": resp_rate >= 22,
        "altered_mentation": altered_mentation,
        "sbp_100_or_less": sbp <= 100,
    }
    score = sum(criteria.values())
    positive = score >= 2
    return {
        "score": score,
        "max_score": 3,
        "tier": "high" if positive else "low",
        "hint": "Positive screen: assess for organ dysfunction and sepsis" if positive else "Negative screen; this does not exclude sepsis",
        "criteria": criteria,
    }


def bmi(weight_kg: float, height_cm: float) -> dict:
    """Body mass index with WHO adult categories (WHO TRS 894, 2000; PMID 11234459).

    The category uses the unrounded value, so 24.98 is reported as 25.0, "normal".
    """
    weight_kg = number("weight_kg", weight_kg, allow_zero=False)
    height_cm = number("height_cm", height_cm, allow_zero=False)
    value = exact(weight_kg) / (exact(height_cm) / 100) ** 2
    if value < 18.5:
        category = "underweight"
    elif value < 25:
        category = "normal"
    elif value < 30:
        category = "overweight"
    else:
        category = "obese"
    return {"bmi": round(float(value), 1), "category": category}


# NEWS2 bands, transcribed from Chart 1 ("The NEWS scoring system") of the RCP report cited
# in news2(). Each entry is (highest value in the band, points); None means no upper limit.
_NEWS2_RESP_RATE = ((8, 3), (11, 1), (20, 0), (24, 2), (None, 3))
_NEWS2_SPO2_SCALE_1 = ((91, 3), (93, 2), (95, 1), (None, 0))
_NEWS2_SPO2_SCALE_2_AIR = ((83, 3), (85, 2), (87, 1), (None, 0))
_NEWS2_SPO2_SCALE_2_OXYGEN = ((83, 3), (85, 2), (87, 1), (92, 0), (94, 1), (96, 2), (None, 3))
_NEWS2_SBP = ((90, 3), (100, 2), (110, 1), (219, 0), (None, 3))
_NEWS2_PULSE = ((40, 3), (50, 1), (90, 0), (110, 1), (130, 2), (None, 3))
_NEWS2_TEMP_TENTHS = ((350, 3), (360, 1), (380, 0), (390, 1), (None, 2))  # tenths of a degree C
_NEWS2_CONSCIOUSNESS = {"alert": 0, "confusion": 3, "voice": 3, "pain": 3, "unresponsive": 3}


def _band_points(value: int, bands: tuple) -> int:
    return next(points for upper, points in bands if upper is None or value <= upper)


def _whole(name: str, value: float) -> int:
    value = number(name, value)
    if not value.is_integer():
        raise ValueError(f"{name} must be a whole number; the NEWS2 chart defines no score between bands")
    return int(value)


def _tenths(name: str, value: float) -> int:
    value = number(name, value)
    # Exact on purpose: a tolerance would let 38.0000005 through as 38.0. round() gives the
    # nearest float to the one-decimal value, which is also what 38.1 parses to.
    if value != round(value, 1):
        raise ValueError(f"{name} must have at most one decimal place; the NEWS2 chart defines no score between bands")
    return round(value * 10)


def news2(
    resp_rate: int,
    spo2: int,
    on_oxygen: bool,
    sbp: int,
    pulse: int,
    consciousness: str,
    temperature_c: float,
    spo2_scale: int = 1,
) -> dict:
    """National Early Warning Score 2.

    Royal College of Physicians. National Early Warning Score (NEWS) 2: Standardising the
    assessment of acute-illness severity in the NHS. London: RCP, 2017. ISBN 978-1-86016-682-2.
    Points: Chart 1. Risk tiers: Chart 2. Responses: Chart 4.

    Not for use in people aged under 16 or in pregnancy. ``spo2_scale=2`` is only for confirmed
    hypercapnic respiratory failure with a prescribed 88-92% target, as decided by a competent
    clinical decision maker; scale 1 applies in all other circumstances.

    ``consciousness`` is one of alert, confusion (new onset only), voice, pain, unresponsive.
    Raises ValueError for a value the chart does not define, instead of rounding it into a band,
    and for a missing one: an unrecorded oxygen status is not the same as breathing air.
    See docs/news2.md.
    """
    if isinstance(spo2_scale, bool) or spo2_scale not in (1, 2):
        raise ValueError("spo2_scale must be 1 or 2")
    on_oxygen = flag("on_oxygen", on_oxygen)
    spo2 = _whole("spo2", spo2)
    if spo2 > 100:
        raise ValueError("spo2 is a percentage and cannot exceed 100")
    if consciousness not in _NEWS2_CONSCIOUSNESS:
        raise ValueError(f"consciousness must be one of {', '.join(_NEWS2_CONSCIOUSNESS)}")

    if spo2_scale == 1:
        spo2_bands = _NEWS2_SPO2_SCALE_1
    else:
        spo2_bands = _NEWS2_SPO2_SCALE_2_OXYGEN if on_oxygen else _NEWS2_SPO2_SCALE_2_AIR

    points = {
        "resp_rate": _band_points(_whole("resp_rate", resp_rate), _NEWS2_RESP_RATE),
        "spo2": _band_points(spo2, spo2_bands),
        "air_or_oxygen": 2 if on_oxygen else 0,
        "sbp": _band_points(_whole("sbp", sbp), _NEWS2_SBP),
        "pulse": _band_points(_whole("pulse", pulse), _NEWS2_PULSE),
        "consciousness": _NEWS2_CONSCIOUSNESS[consciousness],
        "temperature": _band_points(_tenths("temperature_c", temperature_c), _NEWS2_TEMP_TENTHS),
    }
    score = sum(points.values())
    red = [name for name, value in points.items() if value == 3]
    if score >= 7:
        tier, hint = "high", "Emergency assessment by a team with critical care competencies; continuous monitoring"
    elif score >= 5:
        tier, hint = "medium", "Urgent assessment by a clinician or team competent in acute illness; monitor at least hourly"
    elif red:
        tier, hint = "low-medium", "Single red score: urgent ward-based review; monitor at least hourly"
    elif score >= 1:
        tier, hint = "low", "Registered nurse assessment; monitor at least every 4-6 hours"
    else:
        tier, hint = "low", "Continue routine monitoring, at least every 12 hours"
    return {
        "score": score,
        "max_score": 20,
        "tier": tier,
        "hint": hint,
        "points": points,
        "red_score_parameters": red,
        "spo2_scale": spo2_scale,
        "applicability": "Not for use in people aged under 16 or in pregnancy",
    }
