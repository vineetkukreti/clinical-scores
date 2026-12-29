# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, CRB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **CRB-65** pneumonia mortality risk when there is no blood test ([NICE QS110, statement 1](https://www.nice.org.uk/guidance/QS110/chapter/quality-statement-1-mortality-risk-assessment))
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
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
tests/test_api.py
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
| POST | `/api/crb65` | `confusion`, `resp_rate`, `sbp`, `dbp`, `age` |
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |

### CRB-65 is not CURB-65 without urea

CRB-65 gives one point each for new confusion, respiratory rate of 30/min or more,
low blood pressure (systolic under 90 or diastolic 60 mmHg or less) and age 65 or more.
The risk groups differ, so the same number means different things:

| Points | CRB-65 (30-day mortality band in NICE QS110) | CURB-65 tier in this app |
|--------|----------------------------------------------|--------------------------|
| 0      | low (under 1%)                               | low                      |
| 1      | **intermediate** (1% to 10%)                 | **low**                  |
| 2      | intermediate (1% to 10%)                     | moderate                 |
| 3      | high (over 10%)                              | high                     |
| 4      | high (over 10%)                              | high                     |

The API never switches between them. `/api/curb65` without urea is refused (422), and so
is `/api/crb65` with a urea field. The bands are NICE's published figures, not results
measured by this project. NICE now covers pneumonia in
[NG250](https://www.nice.org.uk/guidance/ng250/chapter/Recommendations); check its current
wording before relying on these bands.

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
