"""Clinical Scores: small stateless calculator API (CURB-65, qSOFA, BMI, MEWS).

Educational demo using published formulas. It stores nothing and logs no request
bodies. Do not enter real patient data.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import scores
from .mews import mews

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


class MewsIn(BaseModel):
    resp_rate: int = Field(..., ge=0, le=100)
    pulse: int = Field(..., ge=0, le=300)
    sbp: int = Field(..., ge=30, le=300)
    temperature_c: float = Field(..., ge=20, le=45)
    avpu: Literal["alert", "voice", "pain", "unresponsive"]

    @field_validator("temperature_c")
    @classmethod
    def one_decimal_place(cls, value: float) -> float:
        if abs(value * 10 - round(value * 10)) > 1e-6:
            raise ValueError("must be recorded to the nearest 0.1")
        return value


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["curb65", "qsofa", "bmi", "mews"], "auth_required": bool(API_KEY)}


@app.post("/api/curb65", dependencies=[Depends(require_api_key)])
def post_curb65(body: Curb65In):
    return {**scores.curb65(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa", dependencies=[Depends(require_api_key)])
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/bmi", dependencies=[Depends(require_api_key)])
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/mews", dependencies=[Depends(require_api_key)])
def post_mews(body: MewsIn):
    return {**mews(**body.model_dump()), "disclaimer": DISCLAIMER}
