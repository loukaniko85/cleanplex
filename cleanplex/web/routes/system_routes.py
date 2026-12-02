"""System status and cache-management routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ... import system_status

router = APIRouter(prefix="/api/system", tags=["system"])


class ClearCache(BaseModel):
    kind: str


@router.get("/status")
async def status():
    """Return inference provider, queue depth, disk space and cache sizes."""
    return await system_status.status()


@router.get("/cache")
async def cache():
    """Return cache sizes only."""
    return await system_status.cache_usage()


@router.post("/cache/clear")
async def clear_cache(payload: ClearCache):
    """Delete one cache directory's contents; models are protected."""
    try:
        return await system_status.clear_cache(payload.kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
