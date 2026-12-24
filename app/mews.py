"""Modified Early Warning Score (MEWS), Subbe et al. 2001. Pure function: no I/O, no storage.

Subbe CP, Kruger M, Rutherford P, Gemmel L. Validation of a modified Early Warning
Score in medical admissions. QJM 2001;94(10):521-6. doi:10.1093/qjmed/94.10.521

The bands come from open-access papers that reproduce the table, because the original
is behind a paywall. docs/mews.md lists them and the two values on which they disagree.
"""

from __future__ import annotations

import math
from numbers import Real

# Each entry is (highest value in the band, points); None means no upper limit.
_SBP = ((70, 3), (80, 2), (100, 1), (199, 0), (None, 2))
_PULSE = ((40, 2), (50, 1), (100, 0), (110, 1), (129, 2), (None, 3))
_RESP_RATE = ((8, 2), (14, 0), (20, 1), (29, 2), (None, 3))
_TEMP_TENTHS = ((349, 2), (384, 0), (None, 2))  # tenths of a degree C
_AVPU = {"alert": 0, "voice": 1, "pain": 2, "unresponsive": 3}


def _points(value: int, bands: tuple) -> int:
    return next(points for upper, points in bands if upper is None or value <= upper)


def _steps(field: str, value: object, per_unit: int, resolution: str) -> int:
    """Return value as a whole number of 1/per_unit steps, or raise ValueError.

    The published bands leave gaps between steps (38.4 to 38.5 C, for example), so a
    finer value has no defined score. It is rejected rather than rounded into a band.
    """
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{field}: a finite, non-negative number is required")
    scaled = float(value) * per_unit
    if abs(scaled - round(scaled)) > 1e-6:
        raise ValueError(f"{field}: must be recorded to the nearest {resolution}")
    return round(scaled)


def mews(resp_rate: float, pulse: float, sbp: float, temperature_c: float, avpu: str) -> dict:
    """MEWS, 0 to 14, with points per parameter.

    Raises ValueError for missing values and values the published bands do not define.
    `ambiguities` lists inputs that published copies of the table score differently.
    """
    pulse = _steps("pulse", pulse, 1, "whole number")
    temp_tenths = _steps("temperature_c", temperature_c, 10, "0.1")
    if not isinstance(avpu, str) or avpu not in _AVPU:
        raise ValueError(f"avpu: must be one of {', '.join(_AVPU)}")
    points = {
        "resp_rate": _points(_steps("resp_rate", resp_rate, 1, "whole number"), _RESP_RATE),
        "pulse": _points(pulse, _PULSE),
        "sbp": _points(_steps("sbp", sbp, 1, "whole number"), _SBP),
        "temperature": _points(temp_tenths, _TEMP_TENTHS),
        "avpu": _AVPU[avpu],
    }
    ambiguities = []
    if pulse == 40:
        ambiguities.append("Pulse 40 scored 2; some published tables leave it undefined (<40, then 41-50)")
    if temp_tenths == 350:
        ambiguities.append("Temperature 35.0 scored 0; some published tables score it 2 (<=35.0)")
    score = sum(points.values())
    raised = score >= 5
    return {
        "score": score,
        "max_score": 14,
        "tier": "high" if raised else "low",
        "hint": "Score of 5 or more: urgent clinical review advised"
        if raised
        else "Score below 5; this does not exclude deterioration",
        "points": points,
        "ambiguities": ambiguities,
    }
