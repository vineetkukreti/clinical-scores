# Score definitions

What each score implements and where it comes from. `tests/test_reference_vectors.py`
checks both sides of every threshold below. These tests show that the code matches the
published rules. They say nothing about clinical performance.

The tier names (`low`, `moderate`, `high`) and hint texts are this project's short
paraphrases, not quotations from the papers.

## NEWS2

Seven parameters, 0 to 20. Bands, tiers and the values that are rejected are in [news2.md](news2.md)
and the README. `tests/test_news2.py` checks them.

- Not for use in people aged under 16 or in pregnancy.
- Source: Royal College of Physicians. *National Early Warning Score (NEWS) 2*. London: RCP, 2017. ISBN 978-1-86016-682-2 (no DOI or PMID).

## CURB-65

One point for each criterion, 0 to 5.

| Criterion | Point if |
|-----------|----------|
| Confusion | present |
| Urea | > 7 mmol/L |
| Respiratory rate | >= 30 /min |
| Blood pressure | systolic < 90 mmHg or diastolic <= 60 mmHg |
| Age | >= 65 years |

Tiers: 0-1 low, 2 moderate, 3-5 high.

- Systolic must be higher than diastolic. If it is equal or lower, as when the two are typed the wrong way round,
  no score is given: `InvalidInputError` in Python, HTTP 422 from the API. The values are never swapped, because either
  could be the mistake. This is an input check of this project, not part of the published rule. It cannot find a wrong pair
  that is still in the right order. Rule version 1.0.0 scored such pairs; 1.1.0 refuses them.
- Urea is in mmol/L. A blood urea nitrogen value in mg/dL must be converted first.
- Source: Lim WS et al. Thorax 2003;58(5):377-82. DOI [10.1136/thorax.58.5.377](https://doi.org/10.1136/thorax.58.5.377), PMID 12728155.

## qSOFA

One point for each criterion, 0 to 3. A score of 2 or more is a positive screen.

| Criterion | Point if |
|-----------|----------|
| Respiratory rate | >= 22 /min |
| Mentation | altered |
| Systolic blood pressure | <= 100 mmHg |

- Described for adults with suspected infection. A negative screen does not exclude sepsis.
- Source: Singer M et al. JAMA 2016;315(8):801-10. DOI [10.1001/jama.2016.0287](https://doi.org/10.1001/jama.2016.0287), PMID 26903338.
- Source: Seymour CW et al. JAMA 2016;315(8):762-74. DOI [10.1001/jama.2016.0288](https://doi.org/10.1001/jama.2016.0288), PMID 26903335.

## MEWS

Five parameters, 0 to 14. Bands, sources and the two values on which published copies of the table
disagree are in [mews.md](mews.md). `tests/test_mews.py` checks them.

- Source: Subbe CP et al. QJM 2001;94(10):521-6. DOI [10.1093/qjmed/94.10.521](https://doi.org/10.1093/qjmed/94.10.521), PMID 11588210.

## BMI

Weight in kilograms divided by height in metres squared.

| Category | BMI |
|----------|-----|
| underweight | < 18.5 |
| normal | 18.5 to < 25 |
| overweight | 25 to < 30 |
| obese | >= 30 |

- The returned `bmi` is rounded to one decimal but the category uses the unrounded value, so 24.98 is returned as `25.0` and `normal`.
- Weight and height are used as the exact decimals given, so a BMI of exactly 25 is `overweight` at every height. Rule
  version 1.0.0 used floating-point arithmetic and could put a value on a cut-off in the category below: 30.25 kg at
  110 cm is exactly 25 but was returned as `normal`. Version 1.0.1 corrects this.
- Adult categories only.
- Source: WHO Technical Report Series 894, 2000. PMID 11234459 (no DOI).

## Adding a score

1. Check every input with `app/inputs.py`, so a missing value raises instead of scoring as normal.
2. Add the rule version and citations to `app/provenance.py` and return `provenance(...)` from the endpoint. A test fails for any `POST /api/*` route without an entry.
3. Document its thresholds here or in a page linked from here, and add vectors for both sides of each threshold.
4. Add the score to `TARGETS` in `tools/mutation_check.py` and run it. Every error it makes should be caught ([mutation-testing.md](mutation-testing.md)).
