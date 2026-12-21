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


# --- NEWS2 -------------------------------------------------------------------
# Royal College of Physicians. National Early Warning Score (NEWS) 2:
# Standardising the assessment of acute-illness severity in the NHS.
# Updated report of a working party. London: RCP, 2017. Chart 1 (scoring
# thresholds) and Chart 2/Table 3 (clinical risk / trigger thresholds).
# Bands are applied as "value <= upper bound", so a fractional input that falls
# between two published integer bands is scored in the higher band
# (e.g. SBP 90.5 scores as 91-100).

NEWS2_CITATION = (
    "Royal College of Physicians. National Early Warning Score (NEWS) 2. London: RCP, 2017."
)
NEWS2_VERSION = "RCP-2017"


def _band(value: float, bands: list[tuple[float, int]], top: int) -> int:
    for upper, points in bands:
        if value <= upper:
            return points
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
    """NEWS2 (RCP 2017).

    consciousness: "alert" or one of "confusion" (new), "voice", "pain",
    "unresponsive" (ACVPU). hypercapnic_scale selects SpO2 Scale 2, which must
    only be used for patients with a prescribed 88-92% target range.
    """
    acvpu = {"alert", "confusion", "voice", "pain", "unresponsive"}
    c = consciousness.lower()
    if c not in acvpu:
        raise ValueError(f"consciousness must be one of {sorted(acvpu)}")

    if hypercapnic_scale:
        if spo2 <= 87:
            spo2_pts = _band(spo2, [(83, 3), (85, 2), (87, 1)], 0)
        elif spo2 <= 92 or not on_oxygen:
            spo2_pts = 0  # 88-92, or >=93 on air
        else:
            spo2_pts = _band(spo2, [(94, 1), (96, 2)], 3)  # >=93 on oxygen
    else:
        spo2_pts = _band(spo2, [(91, 3), (93, 2), (95, 1)], 0)

    parameters = {
        "resp_rate": _band(resp_rate, [(8, 3), (11, 1), (20, 0), (24, 2)], 3),
        "spo2": spo2_pts,
        "air_or_oxygen": 2 if on_oxygen else 0,
        "sbp": _band(sbp, [(90, 3), (100, 2), (110, 1), (219, 0)], 3),
        "pulse": _band(pulse, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2)], 3),
        "consciousness": 0 if c == "alert" else 3,
        "temperature": _band(temp_c, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1)], 2),
    }
    score = sum(parameters.values())
    red_flag = any(p == 3 for p in parameters.values())
    if score >= 7:
        risk, response = "high", "Emergency response threshold"
    elif score >= 5:
        risk, response = "medium", "Urgent response threshold"
    elif red_flag:
        risk, response = "low-medium", "Urgent ward-based response (single parameter scoring 3)"
    else:
        risk, response = "low", "Ward-based response" if score else "Continue routine monitoring"
    return {
        "score": score,
        "max_score": 20,
        "risk": risk,
        "response": response,
        "single_parameter_red": red_flag,
        "spo2_scale": 2 if hypercapnic_scale else 1,
        "parameters": parameters,
        "citation": NEWS2_CITATION,
        "version": NEWS2_VERSION,
    }
