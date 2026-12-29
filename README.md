# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **SOFA** Sequential Organ Failure Assessment (Vincent et al., Intensive Care Med 1996; Sepsis-3, Singer et al., JAMA 2016) with 6-organ breakdown, respiratory-support cap handling, optional urine output and baseline delta, and citations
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
  scores.py      # Pure score functions (CURB-65, qSOFA, BMI)
  sofa.py        # Pure SOFA score functions with published citations
  static/        # index.html UI
tests/
  test_api.py
  test_sofa.py   # SOFA boundary reference vectors and API validation tests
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
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |
| POST | `/api/sofa` | `pao2_fio2_mmhg`, `respiratory_support`, `platelets_x10e3_ul`, `bilirubin_mg_dl`, `map_mmhg`, `gcs`, `creatinine_mg_dl` (plus optional vasopressors, `urine_output_ml_day`, `baseline_sofa`) |

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
