"""Live stock screener API (every NSE stock, TradingView-style filters). The engine lives in screener_live.py."""
from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import screener_live as sl

router = APIRouter()


class ScreenFilter(BaseModel):
    field: str
    op: str = "gte"
    value: Optional[float] = None
    value2: Optional[float] = None
    ref: Optional[str] = None
    values: Optional[List[str]] = None


class ScreenRequest(BaseModel):
    filters: List[ScreenFilter] = Field(default_factory=list, max_length=60)
    sectors: Optional[List[str]] = None
    industries: Optional[List[str]] = None
    indices: Optional[List[str]] = None
    buckets: Optional[List[str]] = None
    symbols: Optional[List[str]] = Field(default=None, max_length=2000)
    q: str = Field(default="", max_length=60)
    sort: str = "market_cap_cr"
    order: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    columns: Optional[List[str]] = Field(default=None, max_length=200)


@router.get("/api/screener/v2/meta")
def screener_meta():
    """Field catalogue (labels, units, groups), sector/industry/index lists and the data status."""
    return sl.live.meta()


@router.get("/api/screener/v2/status")
def screener_status():
    return sl.live.status()


@router.post("/api/screener/v2")
def screener_v2(req: ScreenRequest):
    try:
        return sl.live.screen(req.model_dump())
    except sl.ScreenerError as e:
        raise HTTPException(status_code=400, detail=str(e))
