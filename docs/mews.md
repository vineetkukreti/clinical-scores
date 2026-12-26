# Modified Early Warning Score (MEWS)

Implemented in `app/mews.py`, served at `POST /api/mews`.

| Parameter | 3 | 2 | 1 | 0 | 1 | 2 | 3 |
|-----------|---|---|---|---|---|---|---|
| Systolic BP (mmHg) | <=70 | 71-80 | 81-100 | 101-199 | | >=200 | |
| Pulse (/min) | | <=40 | 41-50 | 51-100 | 101-110 | 111-129 | >=130 |
| Respiratory rate (/min) | | <=8 | | 9-14 | 15-20 | 21-29 | >=30 |
| Temperature (°C) | | <=34.9 | | 35.0-38.4 | | >=38.5 | |
| Consciousness (AVPU) | | | | Alert | Voice | Pain | Unresponsive |

The total runs from 0 to 14, the sum of the highest points for each parameter.

## Sources

Original: Subbe CP, Kruger M, Rutherford P, Gemmel L. Validation of a modified Early
Warning Score in medical admissions. QJM 2001;94(10):521-6.
[doi:10.1093/qjmed/94.10.521](https://doi.org/10.1093/qjmed/94.10.521).

**The original table has not been checked.** Only the abstract is free to read. The
bands above were compared with these copies of the table:

| Copy | Pulse of 40 | Temperature of 35.0 °C |
|------|-------------|------------------------|
| [MDCalc](https://www.mdcalc.com/calc/1875/modified-early-warning-score-mews-clinical-deterioration) | undefined (`<40`, then `41-50`) | 0 |
| [PMC10057579](https://pmc.ncbi.nlm.nih.gov/articles/PMC10057579/) | undefined (`<40`, then `41-50`) | 0 |
| [PMC12123234](https://pmc.ncbi.nlm.nih.gov/articles/PMC12123234/) | 2 | 0 |
| [PMC11830366](https://pmc.ncbi.nlm.nih.gov/articles/PMC11830366/) | 2 | 2 |
| [PMC11806647](https://pmc.ncbi.nlm.nih.gov/articles/PMC11806647/) | 2 | 2 |

They agree on every other band, except that PMC12123234 prints the low temperature
band as `<=34`, which leaves 34.1-34.9 undefined.

## Choices made here

- **Pulse of 40** scores 2, as in every copy that defines it.
- **Temperature of 35.0 °C** scores 0. The copies are split, so the other reading would
  add 2 points.
- For both values the response explains the choice in `ambiguities`. The list is empty otherwise.
- Values between bands, such as 38.45 °C or a pulse of 100.5, are rejected, not rounded.
  Missing values are rejected too.
- **Tier:** `high` means a score of 5 or more. The abstract reports that such scores were
  associated with increased risk of death, ICU admission and HDU admission. The tier
  names and hint texts are this project's wording, not the paper's.

## Limits

- The study covered 709 medical emergency admissions to one UK hospital unit in March 2000.
- Hospitals use different versions of MEWS. Some add urine output or oxygen saturation, or
  use other temperature bands. Totals from different versions are not comparable.
- MEWS does not include oxygen saturation or supplemental oxygen, and it is not NEWS2.
- The tests show that the code matches the table above. They say nothing about clinical
  performance.
