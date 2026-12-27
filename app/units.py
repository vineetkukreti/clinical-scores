"""Urea unit conversion for CURB-65. Pure functions: no I/O, no storage.

Labs report the same blood sample as urea in mmol/L, urea in mg/dL or urea nitrogen (BUN) in
mg/dL. The numbers differ by up to 6 times, and each is plausible in another unit, so the unit
must be stated by the caller. It is never guessed from the size of the number.
See docs/urea-units.md.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Optional

# mg/dL -> mmol/L is 10 / molar mass (g/mol). Standard atomic weights (CIAAW, abridged):
# C 12.011, H 1.008, N 14.007, O 15.999. Urea is CO(NH2)2 = 60.056; urea nitrogen counts only
# its two N atoms = 28.014. Exact fractions keep a value that is on the cut-off on it.
UREA_INPUTS = {
    "urea_mmol_l": ("urea", "mmol/L", Fraction(1)),
    "urea_mg_dl": ("urea", "mg/dL", Fraction(10_000, 60_056)),
    "bun_mg_dl": ("urea nitrogen (BUN)", "mg/dL", Fraction(10_000, 28_014)),
}


def resolve_urea(
    urea_mmol_l: Optional[float] = None,
    urea_mg_dl: Optional[float] = None,
    bun_mg_dl: Optional[float] = None,
) -> dict:
    """Return the one urea value given, as entered and in mmol/L.

    Raises ValueError unless exactly one is given, even if two would agree: which of them the
    caller meant is not known. ``used_mmol_l`` is not rounded, because it is what gets scored.
    """
    values = {"urea_mmol_l": urea_mmol_l, "urea_mg_dl": urea_mg_dl, "bun_mg_dl": bun_mg_dl}
    given = [name for name, value in values.items() if value is not None]
    if len(given) != 1:
        found = " and ".join(given) or "none"
        raise ValueError(f"give exactly one of {', '.join(UREA_INPUTS)} (got {found})")
    name = given[0]
    value = values[name]
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    analyte, unit, factor = UREA_INPUTS[name]
    # str() gives the decimal as written, e.g. 19.6098, and Fraction() refuses NaN and infinity.
    exact = Fraction(str(float(value)))
    if exact < 0:
        raise ValueError(f"{name} must be zero or more")
    return {
        "input": name,
        "analyte": analyte,
        "value": value,
        "unit": unit,
        "used_mmol_l": float(exact * factor),
    }
