"""Clinical Scores: small stateless calculator API (CURB-65, qSOFA, BMI).

Educational demo using published formulas. It stores nothing and logs no request
bodies. Do not enter real patient data.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ranges
from . import scores

API_KEY = os.getenv("API_KEY")  # when set, POST /api/* requires header X-API-Key
STATIC_DIR = Path(__file__).parent / "static"
DISCLAIMER = "Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data."

app = FastAPI(title="Clinical Scores", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def require_api_key(x_api_key: Optional[str] = Header(None)) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(401, "Invalid or missing X-API-Key")


class Curb65In(BaseModel):
    confusion: bool
    urea_mmol_l: float = Field(..., ge=0, le=100)
    resp_rate: float = Field(..., ge=0, le=100)
    sbp: float = Field(..., ge=30, le=300)
    dbp: float = Field(..., ge=10, le=200)
    age: float = Field(..., ge=0, le=130)


class QsofaIn(BaseModel):
    resp_rate: float = Field(..., ge=0, le=100)
    altered_mentation: bool
    sbp: float = Field(..., ge=30, le=300)


class BmiIn(BaseModel):
    weight_kg: float = Field(..., gt=0, le=500)
    height_cm: float = Field(..., ge=30, le=250)


class RangeIn(BaseModel, extra="forbid", strict=True):
    """Omitted or null means "not measured". Unknown names are rejected, because a
    misspelt field would otherwise be reported as a missing observation. Strict
    types stop `true` being read as the number 1."""


class Curb65RangeIn(RangeIn):
    confusion: Optional[bool] = None
    urea_mmol_l: Optional[float] = Field(None, ge=0, le=100)
    resp_rate: Optional[float] = Field(None, ge=0, le=100)
    sbp: Optional[float] = Field(None, ge=30, le=300)
    dbp: Optional[float] = Field(None, ge=10, le=200)
    age: Optional[float] = Field(None, ge=0, le=130)


class QsofaRangeIn(RangeIn):
    resp_rate: Optional[float] = Field(None, ge=0, le=100)
    altered_mentation: Optional[bool] = None
    sbp: Optional[float] = Field(None, ge=30, le=300)


@app.post("/api/curb65/range", dependencies=[Depends(require_api_key)])
def post_curb65_range(body: Curb65RangeIn):
    return {**ranges.curb65_range(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa/range", dependencies=[Depends(require_api_key)])
def post_qsofa_range(body: QsofaRangeIn):
    return {**ranges.qsofa_range(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["curb65", "qsofa", "bmi"], "auth_required": bool(API_KEY)}


@app.post("/api/curb65", dependencies=[Depends(require_api_key)])
def post_curb65(body: Curb65In):
    return {**scores.curb65(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa", dependencies=[Depends(require_api_key)])
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/bmi", dependencies=[Depends(require_api_key)])
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "disclaimer": DISCLAIMER}
