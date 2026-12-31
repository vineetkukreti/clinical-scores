"""What an alert is worth at a given event rate. Pure functions plus a small CLI.

The share of alerts that are right (PPV) depends on how common the event is, so
a published PPV cannot be carried to a place with a different event rate.

    PPV = sens * rate / (sens * rate + (1 - spec) * (1 - rate))
    NPV = spec * (1 - rate) / (spec * (1 - rate) + (1 - sens) * rate)

Source: Altman DG, Bland JM. Diagnostic tests 2: predictive values.
BMJ 1994;309:102. doi:10.1136/bmj.309.6947.102

This is arithmetic, not evidence that a score performs in any particular way.
See docs/predictive-values.md.
"""

from __future__ import annotations

import argparse
import math
from typing import Optional, Sequence

ASSUMPTION = (
    "Assumes sensitivity and specificity stay the same at every event rate. "
    "This is often untrue in a new setting; measure them locally."
)
DEFAULT_RATES = (0.02, 0.05, 0.10, 0.20)


def _proportion(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a proportion from 0 to 1, not a percentage")
    return float(value)


def ppv_at(sensitivity: float, specificity: float, event_rate: float) -> Optional[float]:
    """Share of alerts that are right, or None when there would be no alerts."""
    sens = _proportion("sensitivity", sensitivity)
    spec = _proportion("specificity", specificity)
    rate = _proportion("event_rate", event_rate)
    right = sens * rate
    wrong = (1 - spec) * (1 - rate)
    return right / (right + wrong) if right + wrong > 0 else None


def npv_at(sensitivity: float, specificity: float, event_rate: float) -> Optional[float]:
    """Share of silences that are right, or None when every patient would alert."""
    sens = _proportion("sensitivity", sensitivity)
    spec = _proportion("specificity", specificity)
    rate = _proportion("event_rate", event_rate)
    right = spec * (1 - rate)
    missed = (1 - sens) * rate
    return right / (right + missed) if right + missed > 0 else None


def rates_from_counts(tp: int, fp: int, tn: int, fn: int) -> dict:
    """Sensitivity, specificity and event rate from a two-by-two table."""
    for name, count in (("tp", tp), ("fp", fp), ("tn", tn), ("fn", fn)):
        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError(f"{name} must be a whole number")
        if count < 0:
            raise ValueError(f"{name} must not be negative")
    events, non_events = tp + fn, tn + fp
    if events == 0 or non_events == 0:
        raise ValueError("need at least one patient with the event and one without")
    return {
        "sensitivity": tp / events,
        "specificity": tn / non_events,
        "event_rate": events / (events + non_events),
    }


def format_share(value: Optional[float]) -> str:
    """Percentage to one decimal that never rounds an imperfect result to 0% or 100%."""
    if value is None:
        return "not defined"
    if 0 < value < 0.001:
        return "<0.1%"
    if 0.999 < value < 1:
        return ">99.9%"
    return f"{value:.1%}"


def format_table(sensitivity: float, specificity: float, event_rates: Sequence[float]) -> str:
    """Markdown table of PPV and NPV, always followed by the assumption behind it."""
    lines = ["| Event rate | Alerts that are right (PPV) | Silences that are right (NPV) |", "|---|---|---|"]
    for rate in event_rates:
        ppv = format_share(ppv_at(sensitivity, specificity, rate))
        npv = format_share(npv_at(sensitivity, specificity, rate))
        lines.append(f"| {format_share(rate)} | {ppv} | {npv} |")
    return "\n".join([*lines, "", ASSUMPTION])


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.predictive_values",
        description="Show PPV and NPV from a study's two-by-two table at other event rates.",
    )
    for flag, text in (
        ("--tp", "alerted, had the event"),
        ("--fp", "alerted, no event"),
        ("--tn", "no alert, no event"),
        ("--fn", "no alert, had the event"),
    ):
        parser.add_argument(flag, type=int, required=True, help=text)
    parser.add_argument(
        "--rates", type=float, nargs="+", default=DEFAULT_RATES, help="event rates as proportions, e.g. 0.05"
    )
    args = parser.parse_args(argv)
    try:
        study = rates_from_counts(args.tp, args.fp, args.tn, args.fn)
        table = format_table(study["sensitivity"], study["specificity"], [study["event_rate"], *args.rates])
    except ValueError as error:
        parser.error(str(error))
    print(f"Sensitivity {format_share(study['sensitivity'])}, specificity {format_share(study['specificity'])}")
    print("The first row is the event rate in the counts given.\n")
    print(table)


if __name__ == "__main__":
    main()
