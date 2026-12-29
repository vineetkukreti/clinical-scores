"""Published bedside scores. Pure functions: no I/O, no storage."""

from __future__ import annotations

import math


def curb65(
    confusion: bool,
    urea_mmol_l: float,
    resp_rate: float,
    sbp: float,
    dbp: float,
    age: float,
) -> dict:
    """CURB-65 pneumonia severity (Lim et al., Thorax 2003)."""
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


def crb65(confusion: bool, resp_rate: float, sbp: float, dbp: float, age: float) -> dict:
    """CRB-65 pneumonia mortality risk, for use when there is no blood test.

    Criteria and risk bands: NICE quality standard QS110, statement 1.
    https://www.nice.org.uk/guidance/QS110/chapter/quality-statement-1-mortality-risk-assessment

    This is a separate score, not CURB-65 with urea assumed normal: one point is
    already intermediate risk here, but low risk on CURB-65.
    """
    if not isinstance(confusion, bool):
        raise ValueError("confusion must be True or False")
    for name, value in (("resp_rate", resp_rate), ("sbp", sbp), ("dbp", dbp), ("age", age)):
        # A NaN fails every comparison below, so it would silently score as normal.
        if value is None or isinstance(value, bool) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
    criteria = {
        "confusion": confusion,
        "resp_rate_30_or_more": resp_rate >= 30,
        "low_blood_pressure": sbp < 90 or dbp <= 60,
        "age_65_or_more": age >= 65,
    }
    score = sum(criteria.values())
    if score == 0:
        tier, risk = "low", "under 1%"
    elif score <= 2:
        tier, risk = "intermediate", "1% to 10%"
    else:
        tier, risk = "high", "over 10%"
    return {
        "score_name": "CRB-65",
        "score": score,
        "max_score": 4,
        "tier": tier,
        "hint": f"NICE band for death within 30 days: {risk}. Use with clinical judgement when deciding where to treat",
        "criteria": criteria,
    }


def qsofa(resp_rate: float, altered_mentation: bool, sbp: float) -> dict:
    """qSOFA sepsis screen (Singer et al., JAMA 2016)."""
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
    """Body mass index with WHO adult categories."""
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
