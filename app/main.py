"""Clinical Scores: small stateless calculator API (CURB-65, qSOFA, BMI).

Educational demo using published formulas. It stores nothing and logs no request
bodies. Do not enter real patient data.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.routing import APIRoute
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import scores

API_KEY = os.getenv("API_KEY")  # when set, POST /api/* requires header X-API-Key
STATIC_DIR = Path(__file__).parent / "static"
DISCLAIMER = "Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data."

app = FastAPI(title="Clinical Scores", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ScoreRoute(APIRoute):
    """Authenticate before FastAPI reads or decodes the request body."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def authenticated(request: Request) -> Response:
            if API_KEY:
                keys = request.headers.getlist("x-api-key")
                if len(keys) != 1 or not keys[0].isascii() or not hmac.compare_digest(
                    keys[0].encode(), API_KEY.encode()
                ):
                    raise HTTPException(401, "Invalid or missing X-API-Key")
            return await handle(request)

        return authenticated


api = APIRouter(prefix="/api", route_class=ScoreRoute)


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


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["curb65", "qsofa", "bmi"], "auth_required": bool(API_KEY)}


@api.post("/curb65")
def post_curb65(body: Curb65In):
    return {**scores.curb65(**body.model_dump()), "disclaimer": DISCLAIMER}


@api.post("/qsofa")
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "disclaimer": DISCLAIMER}


@api.post("/bmi")
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "disclaimer": DISCLAIMER}


app.include_router(api)
