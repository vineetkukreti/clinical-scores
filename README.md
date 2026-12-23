# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
- Input validation with Pydantic range checks
- Missing values are never imputed: the score functions raise `InvalidInputError` for `None`, NaN, infinite or negative inputs, and the API returns 422
- Every score response carries `provenance`: score id, rule version and citations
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
  inputs.py      # Missing/unusable input checks
  provenance.py  # Rule version and citations per score
  static/        # index.html UI
docs/scores.md   # Thresholds, tiers, citations and known limits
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

Thresholds and sources for each score are in [docs/scores.md](docs/scores.md).

Validation errors list the field and the problem but do not repeat the submitted value.

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
