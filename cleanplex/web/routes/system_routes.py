"""System status and cache-management routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ... import system_status

router = APIRouter(prefix="/api/system", tags=["system"])


class ClearCache(BaseModel):
    kind: str


@router.get("/status")
async def status(refresh: bool = False):
    """Return inference, queue, hardware, disk and cache status.

    ``refresh=1`` re-walks the cache directories instead of using the short-lived
    size cache, for the page's Refresh button.
    """
    return await system_status.status(refresh=refresh)


@router.get("/cache")
async def cache(refresh: bool = False):
    """Return cache sizes only."""
    return await system_status.cache_usage(force=refresh)


@router.post("/cache/clear")
async def clear_cache(payload: ClearCache):
    """Delete one cache directory's contents; models are protected."""
    try:
        return await system_status.clear_cache(payload.kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
