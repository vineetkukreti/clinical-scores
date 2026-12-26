"""Score ranges for incomplete observations. Pure functions: no I/O, no storage.

When an input is None (not measured), the score is not a single number. These
functions return the lowest and highest score the missing inputs still allow, and
whether the risk tier is already settled. They never fill in a normal value.

Each missing input is tried at both ends of its accepted range and passed to the
published rule in `app/scores.py`, so no threshold is repeated here. Two ends are
enough only because every CURB-65 and qSOFA criterion has a single cut-off. A score
with bands on both sides of normal (NEWS2, MEWS) would need a value in every band.

Systolic is always above diastolic, so a known pressure narrows the range of a missing one.
"""

from __future__ import annotations

import math
from itertools import product
from numbers import Real
from typing import Callable, Optional

from . import scores
from .inputs import pressures_possible

# Accepted range of each measurement. Matches the request models in app/main.py (tested).
LIMITS = {
    "urea_mmol_l": (0, 100),
    "resp_rate": (0, 100),
    "sbp": (30, 300),
    "dbp": (10, 200),
    "age": (0, 130),
}
FINDINGS = ("confusion", "altered_mentation")


def _check(name: str, value: object) -> None:
    """Raise ValueError unless value is usable. NaN is an error, not "missing"."""
    if name in FINDINGS:
        if not isinstance(value, bool):
            raise ValueError(f"{name}: must be True, False or None (not assessed)")
        return
    low, high = LIMITS[name]
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name}: must be a finite number or None (not measured)")
    if not low <= value <= high:
        raise ValueError(f"{name}: must be between {low} and {high}")


def _ends(name: str, inputs: dict) -> tuple:
    """The lowest and highest value a missing input can have, given the known ones."""
    if name in FINDINGS:
        return False, True
    low, high = LIMITS[name]
    if name == "sbp" and inputs.get("dbp") is not None:
        low = max(low, math.nextafter(inputs["dbp"], math.inf))
    if name == "dbp" and inputs["sbp"] is not None:
        high = min(high, math.nextafter(inputs["sbp"], -math.inf))
    return low, high


def _score_range(score: Callable[..., dict], inputs: dict) -> dict:
    missing = [name for name, value in inputs.items() if value is None]
    for name, value in inputs.items():
        if value is not None:
            _check(name, value)

    options = [_ends(name, inputs) if value is None else (value,) for name, value in inputs.items()]
    candidates = [dict(zip(inputs, values)) for values in product(*options)]
    if "dbp" in missing:  # with both pressures missing, lowest systolic and highest diastolic cannot be a pair
        candidates = [c for c in candidates if pressures_possible(c["sbp"], c["dbp"])]
    results = sorted((score(**candidate) for candidate in candidates), key=lambda result: result["score"])
    lowest, highest = results[0], results[-1]
    tiers = list(dict.fromkeys(result["tier"] for result in results))
    settled = len(tiers) == 1

    criteria = {}
    for name in lowest["criteria"]:
        seen = {result["criteria"][name] for result in results}
        criteria[name] = seen.pop() if len(seen) == 1 else None

    return {
        "complete": not missing,
        "missing": missing,
        "lowest_score": lowest["score"],
        "highest_score": highest["score"],
        "max_score": lowest["max_score"],
        "possible_tiers": tiers,
        "tier": lowest["tier"] if settled else None,
        "hint": lowest["hint"] if settled else None,
        "criteria": criteria,
    }


def curb65_range(
    confusion: Optional[bool] = None,
    urea_mmol_l: Optional[float] = None,
    resp_rate: Optional[float] = None,
    sbp: Optional[float] = None,
    dbp: Optional[float] = None,
    age: Optional[float] = None,
) -> dict:
    """Range of CURB-65 scores (Lim et al., Thorax 2003) the known inputs allow."""
    return _score_range(
        scores.curb65,
        {
            "confusion": confusion,
            "urea_mmol_l": urea_mmol_l,
            "resp_rate": resp_rate,
            "sbp": sbp,
            "dbp": dbp,
            "age": age,
        },
    )


def qsofa_range(
    resp_rate: Optional[float] = None,
    altered_mentation: Optional[bool] = None,
    sbp: Optional[float] = None,
) -> dict:
    """Range of qSOFA scores (Singer et al., JAMA 2016) the known inputs allow."""
    return _score_range(
        scores.qsofa,
        {"resp_rate": resp_rate, "altered_mentation": altered_mentation, "sbp": sbp},
    )
