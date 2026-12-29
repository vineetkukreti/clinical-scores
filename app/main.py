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
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from . import scores, sofa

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


class SofaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pao2_fio2_mmhg: float = Field(..., gt=0, le=1500, allow_inf_nan=False)
    respiratory_support: StrictBool
    platelets_x10e3_ul: float = Field(..., ge=0, le=5000, allow_inf_nan=False)
    bilirubin_mg_dl: float = Field(..., ge=0, le=100, allow_inf_nan=False)
    map_mmhg: float = Field(..., gt=0, le=300, allow_inf_nan=False)
    gcs: StrictInt = Field(..., ge=3, le=15)
    creatinine_mg_dl: float = Field(..., ge=0, le=50, allow_inf_nan=False)
    dopamine_mcg_kg_min: float = Field(0.0, ge=0, le=100, allow_inf_nan=False)
    dobutamine_any: StrictBool = False
    epinephrine_mcg_kg_min: float = Field(0.0, ge=0, le=20, allow_inf_nan=False)
    norepinephrine_mcg_kg_min: float = Field(0.0, ge=0, le=20, allow_inf_nan=False)
    urine_output_ml_day: Optional[float] = Field(None, ge=0, le=30000, allow_inf_nan=False)
    baseline_sofa: Optional[StrictInt] = Field(None, ge=0, le=24)

    @field_validator(
        "pao2_fio2_mmhg",
        "platelets_x10e3_ul",
        "bilirubin_mg_dl",
        "map_mmhg",
        "creatinine_mg_dl",
        "dopamine_mcg_kg_min",
        "epinephrine_mcg_kg_min",
        "norepinephrine_mcg_kg_min",
        "urine_output_ml_day",
        mode="before",
    )
    @classmethod
    def _reject_bool_for_float(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean is not valid for a numeric field")
        return value


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["curb65", "qsofa", "bmi", "sofa"], "auth_required": bool(API_KEY)}


@app.post("/api/curb65", dependencies=[Depends(require_api_key)])
def post_curb65(body: Curb65In):
    return {**scores.curb65(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa", dependencies=[Depends(require_api_key)])
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/bmi", dependencies=[Depends(require_api_key)])
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/sofa", dependencies=[Depends(require_api_key)])
def post_sofa(body: SofaIn):
    return {**sofa.sofa(**body.model_dump()), "disclaimer": DISCLAIMER}
