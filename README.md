# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: NEWS2, CURB-65, qSOFA, BMI and MEWS.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **NEWS2** acute-illness severity (Royal College of Physicians, 2017) with both SpO2 scales, per-parameter points and red-score detection
- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
- **MEWS** early warning score (Subbe et al., QJM 2001) with points per parameter; see [docs/mews.md](docs/mews.md) for bands and sources
- Input validation with Pydantic range checks
- Missing values are never imputed: the score functions raise `InvalidInputError` for `None`, NaN, infinite or negative inputs, and the API returns 422
- Every score response carries `provenance`: score id, rule version and citations
- Optional API key protection (`X-API-Key` header) for `POST /api/*`
- Stores nothing; scoring functions are pure (`app/scores.py`)
- Single-page HTML UI served at `/`; observations start empty and must all be entered before it calculates
- Dockerfile with non-root user and health check

## Tech stack

Python 3.12, FastAPI, Uvicorn, Pydantic v2, pytest, Docker.

## Project structure

```
app/
  main.py        # FastAPI app, routes, request models, API-key check
  scores.py      # Pure score functions
  mews.py        # Modified Early Warning Score
  inputs.py      # Rejects missing or unusable inputs
  provenance.py  # Rule version and citations per score
  ranges.py      # Lowest and highest score when inputs are missing
  fhir.py        # Score inputs from a FHIR R4 Bundle (library only)
  static/        # index.html UI
evaluation/      # Offline alert-burden evaluation (not in the Docker image)
docs/            # Thresholds, citations and known limits per topic
tests/
Dockerfile
requirements.txt
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000.

### Docker

```bash
docker build -t clinical-scores .
docker run -p 8000:8000 clinical-scores
```

## FHIR R4 input

`app/fhir.py` computes NEWS2, qSOFA, CURB-65 and BMI from a Bundle of coded Observations.
You set how old each reading may be. If an input is missing, stale or unusable, the
result is `incomplete` with the reason, never a score built on a guessed value. The same applies
if a newer reading had to be skipped, so an older normal value cannot hide it.
For NEWS2 you must also state the SpO2 scale; it is never inferred.
It is a Python library only, with no HTTP endpoint. See [docs/fhir.md](docs/fhir.md).

## Configuration

| Variable | Purpose |
|----------|---------|
| `API_KEY` | Optional. If set, `POST /api/*` requires a matching `X-API-Key` header. |
| `PORT`    | Port used by the Docker image (default `8000`). |

## API

If observations are missing, `POST /api/curb65/range` and `POST /api/qsofa/range` take the same fields as
the scores below, with any of them omitted or `null`. They return the lowest and highest score still possible
and whether the risk tier could change; a missing value is never assumed normal.
See [docs/score-ranges.md](docs/score-ranges.md).

| Method | Path | Body |
|--------|------|------|
| GET  | `/health` | — |
| POST | `/api/news2` | `resp_rate`, `spo2`, `on_oxygen`, `sbp`, `pulse`, `consciousness`, `temperature_c`, `spo2_scale` (optional, default `1`) |
| POST | `/api/curb65` | `confusion`, `urea_mmol_l`, `resp_rate`, `sbp`, `dbp`, `age` |
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |
| POST | `/api/mews` | `resp_rate`, `pulse`, `sbp`, `temperature_c`, `avpu` (`alert`, `voice`, `pain`, `unresponsive`) |

Thresholds and sources for each score are in [docs/scores.md](docs/scores.md).

CURB-65 is refused (HTTP 422) if systolic is not higher than diastolic, for example if the two were swapped.

Validation errors list the field and the problem but do not repeat the submitted value.

### NEWS2

Source: Royal College of Physicians. *National Early Warning Score (NEWS) 2: Standardising the
assessment of acute-illness severity in the NHS*. London: RCP, 2017. ISBN 978-1-86016-682-2
([PDF](https://www.rcp.ac.uk/media/a4ibkkbf/news2-final-report_0_0.pdf)). Points follow Chart 1,
risk tiers Chart 2 and response hints (paraphrased) Chart 4.

Example body, which scores 8 (2+1+2+1+1+0+1), tier `high`:

```json
{"resp_rate": 22, "spo2": 94, "on_oxygen": true, "sbp": 105,
 "pulse": 95, "consciousness": "alert", "temperature_c": 38.5}
```

- **Not for** people aged under 16 or in pregnancy. The API does not ask for either, so the caller must check.
- **SpO2 scale 2** is only for confirmed hypercapnic respiratory failure with a prescribed 88-92% target,
  on the decision of a competent clinical decision maker. Scale 1 is the default.
- **`consciousness`** is `alert`, `confusion` (new onset only), `voice`, `pain` or `unresponsive`.
- **Tiers**: `low` (0-4), `low-medium` (0-4 with any single parameter scoring 3), `medium` (5-6), `high` (7 or more).
- **Values between chart bands are rejected** (HTTP 422), not rounded: temperature takes one decimal place,
  the other vital signs whole numbers. Missing vital signs are also rejected, never assumed normal.
  [docs/news2.md](docs/news2.md) explains why and how to round upstream.

## Tests

`ModuleNotFoundError: No module named 'fastapi'` means the dependencies are not installed for the `python` in use.
GitHub Actions runs the same commands on Python 3.12 and 3.14 for every pull request.

Inside the virtual environment from [Setup](#setup):

```bash
pip install -r requirements-dev.txt
python -m pytest
```

To check that the tests would notice a wrong cut-off, point value, unit conversion or skipped input check, run
`python -m tools.mutation_check`. It takes about two minutes on 14 cores; see
[docs/mutation-testing.md](docs/mutation-testing.md).

## Evaluating a score

The offline `evaluation` package (not part of the service) reports alerts per 100 patient-days, sensitivity, PPV,
number needed to evaluate and AUROC at 6, 24 and 72 hours, using only values
available at each scoring time. It shows PPV as a range when follow-up ended too early to judge an alert, and
gives the reason for each missed event. See [docs/evaluation.md](docs/evaluation.md) for
definitions, an example and limitations. Its output is not clinical validation.

## Status

Educational demo (v0.2.0).
