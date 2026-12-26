"""Turn timestamped measurements into score inputs without temporal leakage.

A score calculated at time ``t`` may only use values that were *available* by
``t``. That is not the same as measured by ``t``: a blood sample taken at 08:00
and reported at 09:30 must not influence an 08:30 score. Missing, stale or
conflicting inputs give an unscored point (``score=None``); nothing is imputed.

All times are hours on one per-encounter clock, for example hours since arrival.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from numbers import Real
from typing import Any, Optional


_EPS = 1e-9  # keeps "exactly at the maximum age" usable despite float rounding


def _is_missing(value: Any) -> bool:
    """None, or a NaN of any numeric type (the only values not equal to themselves)."""
    if value is None:
        return True
    try:
        return bool(value != value)
    except (TypeError, ValueError):  # e.g. pandas.NA, whose comparisons are neither true nor false
        return True


def _kind(value: Any) -> type:
    """Tell apart values that are equal but that a score may treat differently.

    True == 1 and Decimal(1) == 1, yet a respiratory rate of 1 is scored and the others are
    refused. All real numbers, including NumPy ones, are one kind.
    """
    if type(value).__name__ in ("bool", "bool_"):  # bool_ is the NumPy 1 name
        return bool
    return Real if isinstance(value, Real) else type(value)


def _differ(a: Any, b: Any) -> bool:
    """Whether two values reported for the same time disagree. A missing one disagrees with any other."""
    return _is_missing(a) or _is_missing(b) or _kind(a) is not _kind(b) or a != b


@dataclass(frozen=True)
class Measurement:
    name: str
    value: Any
    measured_h: float
    available_h: Optional[float] = None  # when the value could be seen; defaults to measured_h

    def __post_init__(self) -> None:
        if self.available_h is None:
            object.__setattr__(self, "available_h", self.measured_h)
        if not (math.isfinite(self.measured_h) and math.isfinite(self.available_h)):
            raise ValueError(f"{self.name}: times must be finite")
        if self.available_h < self.measured_h:
            raise ValueError(f"{self.name}: available_h is before measured_h")


@dataclass(frozen=True)
class ScoredPoint:
    at_h: float
    score: Optional[float]  # None when an input was missing, stale or conflicting
    unusable: tuple[str, ...] = ()  # the inputs that were missing, stale or conflicting

    def __post_init__(self) -> None:
        if not math.isfinite(self.at_h):
            raise ValueError("at_h must be finite")
        if self.score is not None and not math.isfinite(self.score):
            raise ValueError("score must be finite, or None when it could not be calculated")


def score_at(
    measurements: Iterable[Measurement],
    at_h: float,
    score_fn: Callable[[dict], float],
    max_age_h: Mapping[str, float],
) -> ScoredPoint:
    """Score one time point from the most recent usable value of each input.

    ``max_age_h`` names every required input and its maximum age, counted from
    when it was measured. There are no defaults because an acceptable age is a
    clinical decision. Use ``math.inf`` for inputs that do not go stale.

    Different values with the same measurement and availability times conflict, and
    the input is unusable. So do True and 1: they are equal, but scores do not treat them alike.
    The order of ``measurements`` never changes the result.
    """
    if not max_age_h:
        raise ValueError("max_age_h must name at least one input")
    for name, limit in max_age_h.items():
        if math.isnan(limit) or limit < 0:
            raise ValueError(f"{name}: maximum age must be zero or more")

    latest: dict[str, Measurement] = {}
    conflicting: set[str] = set()
    for m in measurements:
        if m.name not in max_age_h or m.available_h > at_h:
            continue
        current = latest.get(m.name)
        # For the same measurement time, a later report is a correction and wins.
        if current is None or (m.measured_h, m.available_h) > (current.measured_h, current.available_h):
            latest[m.name] = m
            conflicting.discard(m.name)
        elif (m.measured_h, m.available_h) == (current.measured_h, current.available_h):
            # Nothing says which is right.
            if _differ(m.value, current.value):
                conflicting.add(m.name)

    unusable = tuple(
        name
        for name, limit in max_age_h.items()
        if name not in latest
        or name in conflicting
        or _is_missing(latest[name].value)
        or at_h - latest[name].measured_h > limit + _EPS
    )
    if unusable:
        return ScoredPoint(at_h, None, unusable)
    return ScoredPoint(at_h, score_fn({name: latest[name].value for name in max_age_h}))
