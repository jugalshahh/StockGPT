"""Fundamentals + screener API."""
import json
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

import fundamentals as fd

router = APIRouter()


@router.get("/api/fundamentals/{symbol}")
def company_fundamentals(symbol: str, detail: bool = True):
    try:
        return fd.get_company(symbol, with_detail=detail)
    except fd.FundamentalsError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/api/screener")
def screener(filters: str = Query("{}", description='JSON: {"pe": {"max": 25}, "roe": {"min": 15}}'),
             sector: Optional[str] = None, q: str = "", sort: str = "market_cap_cr", order: str = "desc",
             limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    try:
        parsed = json.loads(filters or "{}")
        if not isinstance(parsed, dict):
            raise ValueError
        clean = {}
        for k, v in parsed.items():
            if not isinstance(v, dict):
                raise ValueError
            rng = {b: float(v[b]) for b in ("min", "max") if v.get(b) not in (None, "")}
            if rng:
                clean[k] = rng
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="filters must be JSON like {\"pe\": {\"max\": 25}}")
    try:
        return fd.screen(clean, sector=sector or None, q=q, sort=sort, order=order, limit=limit, offset=offset)
    except fd.FundamentalsError as e:
        raise HTTPException(status_code=400, detail=str(e))
