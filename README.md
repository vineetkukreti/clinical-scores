# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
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
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |

### Adult BMI

The [WHO formula and adult cutoffs](https://www.who.int/data/nutrition/nlis/info/malnutrition-in-women) use weight in kilograms divided by squared height in metres. The API converts centimetres to metres and classifies the unrounded result as underweight below 18.5, normal from 18.5 to below 25, overweight from 25 to below 30, and obese from 30 onward.

Only the returned `bmi` is rounded to one decimal place. For example, 60.06 kg at 155 cm gives a BMI just below 25, so the API returns `25.0` with category `normal`. Use the returned `category` instead of recalculating it from the display value.

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
