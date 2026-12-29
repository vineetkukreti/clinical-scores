# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
- Adults only: CURB-65 and qSOFA refuse people under 18, and BMI gives them no category (see [Who the scores are for](#who-the-scores-are-for))
- Input validation with Pydantic range checks
- Optional API key protection (`X-API-Key` header) for `POST /api/*`
- Stores nothing; scoring functions are pure (`app/scores.py`)
- Single-page HTML UI served at `/`
- Dockerfile with non-root user and health check

## Tech stack

Python 3.12, FastAPI, Uvicorn, Pydantic v2, pytest, Docker.

## Project structure

```
app/
  main.py        # FastAPI app, routes, request models, API-key check
  scores.py      # Pure score functions
  static/        # index.html UI
tests/
  test_api.py
  test_adults_only.py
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

## Configuration

| Variable | Purpose |
|----------|---------|
| `API_KEY` | Optional. If set, `POST /api/*` requires a matching `X-API-Key` header. |
| `PORT`    | Port used by the Docker image (default `8000`). |

## API

| Method | Path | Body |
|--------|------|------|
| GET  | `/health` | — |
| POST | `/api/curb65` | `confusion`, `urea_mmol_l`, `resp_rate`, `sbp`, `dbp`, `age` |
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp`, `is_adult` |
| POST | `/api/bmi` | `weight_kg`, `height_cm`, `is_adult` |

### Who the scores are for

Every result has an `applies_to` text. The age limit is 18 for all three scores.

| Score | Under 18 | Basis for the limit |
|-------|----------|---------------------|
| CURB-65 | `422`, no score (uses `age`) | Derived to stratify adults: [Lim et al., Thorax 2003](https://doi.org/10.1136/thorax.58.5.377) |
| qSOFA | `422`, no score (uses `is_adult`) | Described for adult patients: [Singer et al., JAMA 2016](https://doi.org/10.1001/jama.2016.0287). Studied in encounters aged 18 or over: [Seymour et al., JAMA 2016](https://doi.org/10.1001/jama.2016.0288). Sepsis-3 excluded children, who have their own criteria: [Schlapbach et al., JAMA 2024](https://doi.org/10.1001/jama.2024.0179) |
| BMI | `200` with the number, `category: null` and a `note` | Children and adolescents are assessed by BMI-for-age: [WHO fact sheet](https://www.who.int/news-room/fact-sheets/detail/obesity-and-overweight) |

`is_adult` must be JSON `true` or `false`. If it is missing, `null` or text, the
request is refused with `422`; it is never assumed to be `true`. This is a
breaking change for clients that called `/api/qsofa` or `/api/bmi` without it.

The papers support adult use but do not all state 18 in their abstracts; applying
18 to every score is this project's choice. WHO's BMI-for-age reference runs from
5 to 19 years, so at 18 and 19 it overlaps with the adult categories used here.

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
