"""Published bedside scores. Pure functions: no I/O, no storage."""

from __future__ import annotations

ADULT_AGE_YEARS = 18

CURB65_APPLIES_TO = "Adults (18 or over) with community-acquired pneumonia"
QSOFA_APPLIES_TO = "Adults (18 or over) with suspected infection"
BMI_APPLIES_TO = "Categories: adults (18 or over). The BMI number itself is only arithmetic and has no age limit"


class NotApplicableError(ValueError):
    """The score was not developed for this person, so no result may be given."""


def require_adult(is_adult: bool, score_name: str) -> None:
    """Shared adult check. Anything except an explicit True is refused."""
    if is_adult is not True:
        raise NotApplicableError(
            f"{score_name} is only for adults aged {ADULT_AGE_YEARS} or over. "
            "No score was calculated. Use an assessment made for children and young people."
        )


def curb65(
    confusion: bool,
    urea_mmol_l: float,
    resp_rate: float,
    sbp: float,
    dbp: float,
    age: float,
) -> dict:
    """CURB-65 pneumonia severity (Lim et al., Thorax 2003).

    The study stratified adults only, so an age under 18 raises NotApplicableError.
    """
    require_adult(bool(age >= ADULT_AGE_YEARS), "CURB-65")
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
    return {"score": score, "max_score": 5, "tier": tier, "hint": hint, "criteria": criteria, "applies_to": CURB65_APPLIES_TO}


def qsofa(resp_rate: float, altered_mentation: bool, sbp: float, *, is_adult: bool) -> dict:
    """qSOFA sepsis screen (Singer et al., JAMA 2016).

    Developed in encounters aged 18 or over (Seymour et al., JAMA 2016), so
    is_adult=False raises NotApplicableError.
    """
    require_adult(is_adult, "qSOFA")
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
        "applies_to": QSOFA_APPLIES_TO,
    }


def bmi(weight_kg: float, height_cm: float, *, is_adult: bool) -> dict:
    """Body mass index with WHO adult categories.

    The number is returned at any age. The category is None unless is_adult is
    True, because children need charts adjusted for age and sex.
    """
    value = weight_kg / (height_cm / 100) ** 2
    if is_adult is not True:
        return {
            "bmi": round(value, 1),
            "category": None,
            "note": "No category: adult cut-offs do not apply under 18. Use a BMI-for-age chart adjusted for age and sex.",
            "applies_to": BMI_APPLIES_TO,
        }
    if value < 18.5:
        category = "underweight"
    elif value < 25:
        category = "normal"
    elif value < 30:
        category = "overweight"
    else:
        category = "obese"
    return {"bmi": round(value, 1), "category": category, "note": None, "applies_to": BMI_APPLIES_TO}
