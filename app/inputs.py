"""Input checks for the pure score functions.

Every comparison with NaN is False, so an unchecked missing value would score as
"criterion not met" and make an unassessed patient look low risk. These helpers
reject such values instead of imputing them.
"""

from __future__ import annotations

import math
from fractions import Fraction
from numbers import Real


class InvalidInputError(ValueError):
    """A score input is missing or unusable, so no score can be given."""

    def __init__(self, field: str, reason: str):
        self.field = field
        super().__init__(f"{field}: {reason}")


def number(field: str, value: object, *, allow_zero: bool = True) -> float:
    """Return value as a finite, non-negative float, or raise InvalidInputError.

    Negative values are rejected because no input here can be negative and
    sentinels such as -1 or -999 are commonly used to encode "missing".
    """
    if isinstance(value, bool) or not isinstance(value, Real):
        raise InvalidInputError(field, "a number is required")
    result = float(value)
    if not math.isfinite(result):
        raise InvalidInputError(field, "value is missing or not finite")
    if result < 0 or (result == 0 and not allow_zero):
        raise InvalidInputError(field, "must be zero or more" if allow_zero else "must be greater than zero")
    return result


def pressures_possible(sbp: float, dbp: float) -> bool:
    """Whether two pressures can be one reading: systolic is the peak and diastolic the trough.

    Only an impossible pair is refused. A narrow or wide gap can be real, so it is not judged here.
    """
    return sbp > dbp


def exact(value: float) -> Fraction:
    """Return the decimal number that a finite float was written as, e.g. 1.1 as 11/10.

    For arithmetic before a comparison with a cut-off. Float rounding can move a result that is
    exactly on the cut-off to the wrong side: 30.25 / 1.1**2 gives 24.999999999999996, not 25.
    """
    return Fraction(str(float(value)))


def flag(field: str, value: object) -> bool:
    """Return value as a bool, or raise InvalidInputError.

    Accepts anything equal to True or False (so 0/1 and numpy booleans work) but
    not None, NaN or strings: an unassessed finding is not an absent finding.
    """
    try:
        if value == True or value == False:  # noqa: E712
            return bool(value)
    except (TypeError, ValueError):  # e.g. pandas.NA, arrays
        pass
    raise InvalidInputError(field, "true or false is required")
