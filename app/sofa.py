"""SOFA (Sequential [Sepsis-Related] Organ Failure Assessment) score.

Pure scoring functions with no I/O or storage. Implements the classic 6-organ
SOFA score (0-24) published by Vincent et al. (Intensive Care Med 1996) and
adopted in the Sepsis-3 consensus definitions (Singer et al., JAMA 2016).
"""

from __future__ import annotations

import math
from typing import Any, Optional

RULE_VERSION = "SOFA-1996/Sepsis-3-2016"

CITATIONS: tuple[dict[str, Any], ...] = (
    {
        "authors": "Vincent JL, Moreno R, Takala J, et al.",
        "title": "The SOFA (Sepsis-related Organ Failure Assessment) score to describe organ dysfunction/failure",
        "journal": "Intensive Care Med",
        "year": 1996,
        "volume_pages": "22(7):707-710",
        "url": "https://doi.org/10.1007/BF01709751",
    },
    {
        "authors": "Singer M, Deutschman CS, Seymour CW, et al.",
        "title": "The Third International Consensus Definitions for Sepsis and Septic Shock (Sepsis-3)",
        "journal": "JAMA",
        "year": 2016,
        "volume_pages": "315(8):801-810",
        "url": "https://doi.org/10.1001/jama.2016.0287",
    },
)

FORMULA_NOTES: tuple[str, ...] = (
    "Implements classic SOFA (Vincent et al. 1996 / Sepsis-3 Table 1, 2016), not the 2025 SOFA-2 update.",
    "Respiratory scores of 3 and 4 require respiratory support; PaO2/FiO2 < 200 mmHg without respiratory support is capped at 2.",
    "Continuous intervals resolve Vincent 1996 Table 3 print gaps, matching Sepsis-3 Table 1: bilirubin [1.2, 2.0), [2.0, 6.0), [6.0, 12.0), >=12.0 mg/dL; creatinine [1.2, 2.0), [2.0, 3.5), [3.5, 5.0), >=5.0 mg/dL.",
    "Cardiovascular vasopressor doses (mcg/kg/min) reflect administration for at least 1 hour; the highest applicable tier across MAP and all vasoactive agents is scored.",
)


def _validate_number(
    value: Any,
    name: str,
    *,
    min_value: float = 0.0,
    strictly_positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be a finite number")
    if strictly_positive:
        if num <= min_value:
            raise ValueError(f"{name} must be > {min_value}")
    elif num < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    return num


def _validate_int(value: Any, name: str, *, min_value: int, max_value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < min_value or value > max_value:
        raise ValueError(f"{name} must be between {min_value} and {max_value}")
    return value


def _validate_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def score_respiration(pao2_fio2_mmhg: float, respiratory_support: bool) -> dict[str, Any]:
    """Score the SOFA respiratory system (0-4)."""
    pf = _validate_number(pao2_fio2_mmhg, "pao2_fio2_mmhg", min_value=0.0, strictly_positive=True)
    support = _validate_bool(respiratory_support, "respiratory_support")

    if pf >= 400:
        return {
            "score": 0,
            "criterion": "PaO2/FiO2 >= 400 mmHg",
            "capped_without_respiratory_support": False,
        }
    if pf >= 300:
        return {
            "score": 1,
            "criterion": "PaO2/FiO2 300 to <400 mmHg",
            "capped_without_respiratory_support": False,
        }
    if pf >= 200:
        return {
            "score": 2,
            "criterion": "PaO2/FiO2 200 to <300 mmHg",
            "capped_without_respiratory_support": False,
        }
    if not support:
        return {
            "score": 2,
            "criterion": "PaO2/FiO2 < 200 mmHg without respiratory support (capped at 2)",
            "capped_without_respiratory_support": True,
        }
    if pf >= 100:
        return {
            "score": 3,
            "criterion": "PaO2/FiO2 100 to <200 mmHg with respiratory support",
            "capped_without_respiratory_support": False,
        }
    return {
        "score": 4,
        "criterion": "PaO2/FiO2 < 100 mmHg with respiratory support",
        "capped_without_respiratory_support": False,
    }


def score_coagulation(platelets_x10e3_ul: float) -> dict[str, Any]:
    """Score the SOFA coagulation system (0-4) from platelet count (x10^3/uL)."""
    plt = _validate_number(platelets_x10e3_ul, "platelets_x10e3_ul", min_value=0.0)
    if plt >= 150:
        return {"score": 0, "criterion": "Platelets >= 150 x10^3/uL"}
    if plt >= 100:
        return {"score": 1, "criterion": "Platelets 100 to <150 x10^3/uL"}
    if plt >= 50:
        return {"score": 2, "criterion": "Platelets 50 to <100 x10^3/uL"}
    if plt >= 20:
        return {"score": 3, "criterion": "Platelets 20 to <50 x10^3/uL"}
    return {"score": 4, "criterion": "Platelets < 20 x10^3/uL"}


def score_liver(bilirubin_mg_dl: float) -> dict[str, Any]:
    """Score the SOFA liver system (0-4) from total bilirubin (mg/dL)."""
    bili = _validate_number(bilirubin_mg_dl, "bilirubin_mg_dl", min_value=0.0)
    if bili < 1.2:
        return {"score": 0, "criterion": "Bilirubin < 1.2 mg/dL"}
    if bili < 2.0:
        return {"score": 1, "criterion": "Bilirubin 1.2 to <2.0 mg/dL"}
    if bili < 6.0:
        return {"score": 2, "criterion": "Bilirubin 2.0 to <6.0 mg/dL"}
    if bili < 12.0:
        return {"score": 3, "criterion": "Bilirubin 6.0 to <12.0 mg/dL"}
    return {"score": 4, "criterion": "Bilirubin >= 12.0 mg/dL"}


def score_cardiovascular(
    map_mmhg: float,
    *,
    dopamine_mcg_kg_min: float = 0.0,
    dobutamine_any: bool = False,
    epinephrine_mcg_kg_min: float = 0.0,
    norepinephrine_mcg_kg_min: float = 0.0,
) -> dict[str, Any]:
    """Score the SOFA cardiovascular system (0-4) from MAP and vasoactive agents."""
    map_val = _validate_number(map_mmhg, "map_mmhg", min_value=0.0, strictly_positive=True)
    dopa = _validate_number(dopamine_mcg_kg_min, "dopamine_mcg_kg_min", min_value=0.0)
    dobu = _validate_bool(dobutamine_any, "dobutamine_any")
    epi = _validate_number(epinephrine_mcg_kg_min, "epinephrine_mcg_kg_min", min_value=0.0)
    norepi = _validate_number(norepinephrine_mcg_kg_min, "norepinephrine_mcg_kg_min", min_value=0.0)

    tier4_reasons: list[str] = []
    if dopa > 15:
        tier4_reasons.append("dopamine > 15 mcg/kg/min")
    if epi > 0.1:
        tier4_reasons.append("epinephrine > 0.1 mcg/kg/min")
    if norepi > 0.1:
        tier4_reasons.append("norepinephrine > 0.1 mcg/kg/min")
    if tier4_reasons:
        return {"score": 4, "criterion": "; ".join(tier4_reasons)}

    tier3_reasons: list[str] = []
    if dopa > 5:
        tier3_reasons.append("dopamine > 5 to 15 mcg/kg/min")
    if epi > 0:
        tier3_reasons.append("epinephrine <= 0.1 mcg/kg/min")
    if norepi > 0:
        tier3_reasons.append("norepinephrine <= 0.1 mcg/kg/min")
    if tier3_reasons:
        return {"score": 3, "criterion": "; ".join(tier3_reasons)}

    tier2_reasons: list[str] = []
    if dopa > 0:
        tier2_reasons.append("dopamine <= 5 mcg/kg/min")
    if dobu:
        tier2_reasons.append("dobutamine (any dose)")
    if tier2_reasons:
        return {"score": 2, "criterion": "; ".join(tier2_reasons)}

    if map_val < 70:
        return {"score": 1, "criterion": "MAP < 70 mmHg (no vasopressors)"}
    return {"score": 0, "criterion": "MAP >= 70 mmHg (no vasopressors)"}


def score_cns(gcs: int) -> dict[str, Any]:
    """Score the SOFA central nervous system (0-4) from Glasgow Coma Scale (3-15)."""
    gcs_val = _validate_int(gcs, "gcs", min_value=3, max_value=15)
    if gcs_val == 15:
        return {"score": 0, "criterion": "GCS 15"}
    if gcs_val >= 13:
        return {"score": 1, "criterion": "GCS 13-14"}
    if gcs_val >= 10:
        return {"score": 2, "criterion": "GCS 10-12"}
    if gcs_val >= 6:
        return {"score": 3, "criterion": "GCS 6-9"}
    return {"score": 4, "criterion": "GCS < 6 (3-5)"}


def score_renal(
    creatinine_mg_dl: float,
    urine_output_ml_day: Optional[float] = None,
) -> dict[str, Any]:
    """Score the SOFA renal system (0-4) from creatinine (mg/dL) and optional urine output (mL/day)."""
    cr = _validate_number(creatinine_mg_dl, "creatinine_mg_dl", min_value=0.0)
    if cr < 1.2:
        cr_score, cr_reason = 0, "Creatinine < 1.2 mg/dL"
    elif cr < 2.0:
        cr_score, cr_reason = 1, "Creatinine 1.2 to <2.0 mg/dL"
    elif cr < 3.5:
        cr_score, cr_reason = 2, "Creatinine 2.0 to <3.5 mg/dL"
    elif cr < 5.0:
        cr_score, cr_reason = 3, "Creatinine 3.5 to <5.0 mg/dL"
    else:
        cr_score, cr_reason = 4, "Creatinine >= 5.0 mg/dL"

    if urine_output_ml_day is None:
        return {
            "score": cr_score,
            "criterion": cr_reason,
            "urine_output_evaluated": False,
        }

    uo = _validate_number(urine_output_ml_day, "urine_output_ml_day", min_value=0.0)
    if uo < 200:
        uo_score, uo_reason = 4, "Urine output < 200 mL/day"
    elif uo < 500:
        uo_score, uo_reason = 3, "Urine output 200 to <500 mL/day"
    else:
        uo_score, uo_reason = 0, "Urine output >= 500 mL/day"

    if uo_score > cr_score:
        final_score, criterion = uo_score, uo_reason
    elif cr_score == uo_score and uo_score > 0:
        final_score, criterion = cr_score, f"{cr_reason}; {uo_reason}"
    else:
        final_score, criterion = cr_score, cr_reason

    return {
        "score": final_score,
        "criterion": criterion,
        "urine_output_evaluated": True,
    }


def sofa(
    *,
    pao2_fio2_mmhg: float,
    respiratory_support: bool,
    platelets_x10e3_ul: float,
    bilirubin_mg_dl: float,
    map_mmhg: float,
    gcs: int,
    creatinine_mg_dl: float,
    dopamine_mcg_kg_min: float = 0.0,
    dobutamine_any: bool = False,
    epinephrine_mcg_kg_min: float = 0.0,
    norepinephrine_mcg_kg_min: float = 0.0,
    urine_output_ml_day: Optional[float] = None,
    baseline_sofa: Optional[int] = None,
) -> dict[str, Any]:
    """Calculate the classic SOFA score (Vincent et al. 1996; Sepsis-3, Singer et al. 2016)."""
    if baseline_sofa is not None:
        baseline_sofa = _validate_int(baseline_sofa, "baseline_sofa", min_value=0, max_value=24)

    subscores = {
        "respiration": score_respiration(pao2_fio2_mmhg, respiratory_support),
        "coagulation": score_coagulation(platelets_x10e3_ul),
        "liver": score_liver(bilirubin_mg_dl),
        "cardiovascular": score_cardiovascular(
            map_mmhg,
            dopamine_mcg_kg_min=dopamine_mcg_kg_min,
            dobutamine_any=dobutamine_any,
            epinephrine_mcg_kg_min=epinephrine_mcg_kg_min,
            norepinephrine_mcg_kg_min=norepinephrine_mcg_kg_min,
        ),
        "cns": score_cns(gcs),
        "renal": score_renal(creatinine_mg_dl, urine_output_ml_day),
    }

    total = sum(item["score"] for item in subscores.values())

    if baseline_sofa is not None:
        delta = total - baseline_sofa
        organ_dysfunction = delta >= 2
        hint = (
            f"SOFA change {delta:+d} from baseline {baseline_sofa}: meets Sepsis-3 organ dysfunction criterion (acute increase >= 2) if infection is suspected or confirmed."
            if organ_dysfunction
            else f"SOFA change {delta:+d} from baseline {baseline_sofa}: below the Sepsis-3 organ dysfunction threshold (acute increase >= 2)."
        )
    else:
        delta = None
        organ_dysfunction = None
        hint = (
            "Compare with baseline SOFA: Sepsis-3 defines organ dysfunction as an acute increase >= 2 points "
            "(baseline can be assumed 0 only in patients not known to have preexisting organ dysfunction)."
        )

    return {
        "score": total,
        "max_score": 24,
        "subscores": subscores,
        "baseline_sofa": baseline_sofa,
        "delta_from_baseline": delta,
        "sepsis3_organ_dysfunction": organ_dysfunction,
        "hint": hint,
        "rule_version": RULE_VERSION,
        "citations": [dict(c) for c in CITATIONS],
        "notes": list(FORMULA_NOTES),
    }
