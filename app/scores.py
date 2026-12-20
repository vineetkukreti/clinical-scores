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
# Updated report of a working party. London: RCP, 2017.
# Bands below transcribe the NEWS2 scoring chart (Chart 1) verbatim.
# Integer-valued parameters (RR, SpO2, SBP, pulse) take integers, as recorded
# on the chart; temperature uses one decimal place.


def _band(value: float, bands: list[tuple[float, int]], top: int) -> int:
    """Return the points of the first band whose inclusive upper bound >= value."""
    for upper, points in bands:
        if value <= upper:
            return points
    return top


def _news2_spo2(spo2: int, on_oxygen: bool, scale: int) -> int:
    if scale == 1:
        return _band(spo2, [(91, 3), (93, 2), (95, 1)], 0)
    # Scale 2 (target 88-92%, e.g. hypercapnic respiratory failure)
    if spo2 <= 87:
        return _band(spo2, [(83, 3), (85, 2), (87, 1)], 0)
    if spo2 <= 92 or not on_oxygen:
        return 0  # 88-92 any, or >=93 on air
    return _band(spo2, [(94, 1), (96, 2)], 3)  # >=93 on oxygen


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
    """NEWS2 aggregate score (Royal College of Physicians, 2017).

    consciousness is ACVPU: "A" (alert) scores 0; "C" (new confusion), "V", "P"
    or "U" score 3. spo2_scale=2 should only be used when a clinician has
    prescribed a target SpO2 of 88-92%.
    """
    consciousness = consciousness.upper()
    if consciousness not in {"A", "C", "V", "P", "U"}:
        raise ValueError("consciousness must be one of A, C, V, P, U")
    if spo2_scale not in (1, 2):
        raise ValueError("spo2_scale must be 1 or 2")
    temp = round(temperature_c, 1)
    parameters = {
        "resp_rate": _band(resp_rate, [(8, 3), (11, 1), (20, 0), (24, 2)], 3),
        "spo2": _news2_spo2(spo2, on_oxygen, spo2_scale),
        "air_or_oxygen": 2 if on_oxygen else 0,
        "sbp": _band(sbp, [(90, 3), (100, 2), (110, 1), (219, 0)], 3),
        "pulse": _band(pulse, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2)], 3),
        "consciousness": 0 if consciousness == "A" else 3,
        "temperature": _band(temp, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1)], 2),
    }
    score = sum(parameters.values())
    single_red = any(p == 3 for p in parameters.values())
    # RCP 2017 Table 1 / Chart 2: clinical risk thresholds
    if score >= 7:
        tier, hint = "high", "Emergency assessment by a clinical team with critical-care competencies"
    elif score >= 5:
        tier, hint = "medium", "Urgent review by a clinician skilled in assessing acute illness"
    elif single_red:
        tier, hint = "low-medium", "Score of 3 in a single parameter: urgent ward-based clinician review"
    else:
        tier, hint = "low", "Ward-based response; continue routine monitoring"
    return {
        "score": score,
        "max_score": 20,
        "tier": tier,
        "hint": hint,
        "single_parameter_3": single_red,
        "spo2_scale": spo2_scale,
        "parameters": parameters,
    }
