"""Reply shapes. ``score_only`` leaves out every conclusion drawn from the score."""

from __future__ import annotations

from typing import Literal

View = Literal["full", "score_only"]

# Published source of each formula, named without any statement about the result.
SOURCES = {
    "curb65": "Lim WS et al. Thorax 2003;58(5):377-382. doi:10.1136/thorax.58.5.377",
    "qsofa": "Singer M et al. JAMA 2016;315(8):801-810. doi:10.1001/jama.2016.0287",
    "bmi": "World Health Organization. Technical Report Series 894 (2000)",
}

# An allowlist, not a list of things to remove: a field added to a score later
# stays out of this view until someone decides that it is not a conclusion.
SCORE_ONLY_FIELDS = ("score", "max_score", "bmi", "criteria")


def score_only(score_id: str, result: dict) -> dict:
    """Return the numbers, criteria and source of ``result``, with no tier, hint or category."""
    kept = {name: result[name] for name in SCORE_ONLY_FIELDS if name in result}
    return {"view": "score_only", "score_id": score_id, **kept, "source": SOURCES[score_id]}
