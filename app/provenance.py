"""Where each score comes from. Returned with every API result for traceability."""

from __future__ import annotations

# "version" identifies this implementation's rules (thresholds, tiers, hints).
# Change it whenever the same inputs could give a different result.
PROVENANCE: dict[str, dict] = {
    "news2": {
        "version": "1.0.0",
        "citations": [
            {
                "text": "Royal College of Physicians. National Early Warning Score (NEWS) 2. London: RCP, 2017",
                "doi": None,
                "pmid": None,
                "isbn": "978-1-86016-682-2",
            },
        ],
    },
    "curb65": {
        "version": "1.0.0",
        "citations": [
            {"text": "Lim WS et al. Thorax 2003;58(5):377-82", "doi": "10.1136/thorax.58.5.377", "pmid": "12728155"},
        ],
    },
    "qsofa": {
        "version": "1.0.0",
        "citations": [
            {"text": "Singer M et al. JAMA 2016;315(8):801-10", "doi": "10.1001/jama.2016.0287", "pmid": "26903338"},
            {"text": "Seymour CW et al. JAMA 2016;315(8):762-74", "doi": "10.1001/jama.2016.0288", "pmid": "26903335"},
        ],
    },
    "mews": {
        "version": "1.0.0",
        "citations": [
            {"text": "Subbe CP et al. QJM 2001;94(10):521-6", "doi": "10.1093/qjmed/94.10.521", "pmid": "11588210"},
        ],
    },
    "bmi": {
        "version": "1.0.1",
        "citations": [
            {"text": "WHO Technical Report Series 894, 2000", "doi": None, "pmid": "11234459"},
        ],
    },
}


def provenance(score_id: str) -> dict:
    """Return the score id, rule version and citations for one score."""
    return {"score_id": score_id, **PROVENANCE[score_id]}
