"""Published bedside scores. Pure functions: no I/O, no storage.

Missing or unusable inputs raise InvalidInputError; they are never imputed.
Thresholds and citations are documented in docs/scores.md.
"""

from __future__ import annotations

from .inputs import flag, number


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
    """
    confusion = flag("confusion", confusion)
    urea_mmol_l = number("urea_mmol_l", urea_mmol_l)
    resp_rate = number("resp_rate", resp_rate)
    sbp = number("sbp", sbp)
    dbp = number("dbp", dbp)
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
    value = weight_kg / (height_cm / 100) ** 2
    if value < 18.5:
        category = "underweight"
    elif value < 25:
        category = "normal"
    elif value < 30:
        category = "overweight"
    else:
        category = "obese"
    return {"bmi": round(value, 1), "category": category}
