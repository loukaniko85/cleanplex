"""System status and cache-management routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ... import database as db
from ... import system_status

router = APIRouter(prefix="/api/system", tags=["system"])


class ClearCache(BaseModel):
    kind: str


class ResetPayload(BaseModel):
    confirm: bool = False


async def _require_idle() -> None:
    if await db.get_scanning_guids():
        raise HTTPException(status_code=409, detail="Stop the running scans first")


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


@router.post("/reset/scans")
async def reset_scans(payload: ResetPayload):
    """Delete every segment and return all titles to pending for a fresh scan."""
    if not payload.confirm:
        raise HTTPException(status_code=422, detail="Reset requires confirm=true")
    await _require_idle()
    return await system_status.reset_scans()


@router.post("/reset/models")
async def reset_models(payload: ResetPayload):
    """Delete downloaded NudeNet/SigLIP weights; they download again on the next scan."""
    if not payload.confirm:
        raise HTTPException(status_code=422, detail="Reset requires confirm=true")
    await _require_idle()
    return await system_status.reset_models()
