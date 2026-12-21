# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: NEWS2, CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **NEWS2** early warning score (Royal College of Physicians, 2017): SpO2 Scale 1 and Scale 2, per-parameter points, RCP clinical-risk band (low / low-medium for a single red score / medium / high). Reference test vectors cover every chart band edge in `tests/test_news2.py`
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
tests/          # test_api.py, test_news2.py (reference vectors)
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
| POST | `/api/news2` | `resp_rate`, `spo2`, `on_oxygen`, `sbp`, `pulse`, `consciousness` (A/C/V/P/U), `temperature_c`, `spo2_scale` (1 or 2, default 1; choose 2 only for confirmed hypercapnic respiratory failure) |
| POST | `/api/curb65` | `confusion`, `urea_mmol_l`, `resp_rate`, `sbp`, `dbp`, `age` |
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
