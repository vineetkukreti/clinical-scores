"""Published bedside scores. Pure functions: no I/O, no storage."""

from __future__ import annotations


def curb65(
    confusion: bool,
    urea_mmol_l: float,
    resp_rate: float,
    sbp: float,
    dbp: float,
    age: float,
) -> dict:
    """CURB-65 pneumonia severity (Lim et al., Thorax 2003;58:377-82. doi:10.1136/thorax.58.5.377)."""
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
    """qSOFA sepsis screen (Singer et al., JAMA 2016;315:801-10. doi:10.1001/jama.2016.0287;
    derivation: Seymour et al., JAMA 2016;315:762-74. doi:10.1001/jama.2016.0288)."""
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


# --- NEWS2 -----------------------------------------------------------------
# Royal College of Physicians. National Early Warning Score (NEWS) 2:
# Standardising the assessment of acute-illness severity in the NHS.
# Updated report of a working party. London: RCP, 2017.
# https://www.rcp.ac.uk/improving-care/resources/national-early-warning-score-news-2/
# Bands below transcribe Chart 1 of that report. Inputs between the published
# integer bands (e.g. RR 20.5) fall into the lower band (threshold at the band's upper edge).

NEWS2_CITATION = "Royal College of Physicians. National Early Warning Score (NEWS) 2. London: RCP; 2017."
NEWS2_VERSION = "NEWS2 (RCP 2017)"


def _band(value: float, bands: list[tuple[float, int]], top: int) -> int:
    """Return points for the first band whose upper edge (inclusive) >= value."""
    for upper, pts in bands:
        if value <= upper:
            return pts
    return top


def news2(
    resp_rate: float,
    spo2: float,
    on_oxygen: bool,
    sbp: float,
    pulse: float,
    consciousness: str,
    temp_c: float,
    hypercapnic_scale: bool = False,
) -> dict:
    """NEWS2 aggregate score (RCP 2017).

    consciousness: "A" (alert) or one of "C" (new confusion), "V", "P", "U" (ACVPU).
    hypercapnic_scale: use SpO2 Scale 2 (target 88-92%), only when a clinician has
    prescribed it for confirmed hypercapnic respiratory failure.
    """
    level = consciousness.strip().upper()
    if level not in {"A", "C", "V", "P", "U"}:
        raise ValueError("consciousness must be one of A, C, V, P, U")

    if hypercapnic_scale:
        if spo2 >= 93 and on_oxygen:
            spo2_pts = _band(spo2, [(94, 1), (96, 2)], 3)
        else:
            spo2_pts = _band(spo2, [(83, 3), (85, 2), (87, 1)], 0)
    else:
        spo2_pts = _band(spo2, [(91, 3), (93, 2), (95, 1)], 0)

    params = {
        "resp_rate": _band(resp_rate, [(8, 3), (11, 1), (20, 0), (24, 2)], 3),
        "spo2": spo2_pts,
        "air_or_oxygen": 2 if on_oxygen else 0,
        "sbp": _band(sbp, [(90, 3), (100, 2), (110, 1), (219, 0)], 3),
        "pulse": _band(pulse, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2)], 3),
        "consciousness": 0 if level == "A" else 3,
        "temperature": _band(temp_c, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1)], 2),
    }
    score = sum(params.values())
    red_flag = any(v == 3 for v in params.values())
    if score >= 7:
        tier, hint = "high", "Emergency response threshold: urgent assessment by a clinical team with critical-care competencies"
    elif score >= 5:
        tier, hint = "medium", "Urgent response threshold: urgent review by a clinician competent in assessing acutely ill patients"
    elif red_flag:
        tier, hint = "low-medium", "Single parameter scoring 3: urgent ward-based response"
    else:
        tier, hint = "low", "Ward-based response; continue routine monitoring"
    return {
        "score": score,
        "max_score": 20,
        "tier": tier,
        "hint": hint,
        "single_parameter_3": red_flag,
        "spo2_scale": 2 if hypercapnic_scale else 1,
        "parameters": params,
        "score_version": NEWS2_VERSION,
        "citation": NEWS2_CITATION,
    }
