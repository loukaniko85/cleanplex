"""Watched-folder import status and manual scan routes."""

from __future__ import annotations

from fastapi import APIRouter

from ... import database as db
from ... import import_watch

router = APIRouter(prefix="/api/import", tags=["import"])


@router.get("/watch/status")
async def watch_status():
    """Return the watched-folder setting, counts and last errors."""
    return {
        "directory": await db.get_setting("import_watch_dir", ""),
        "counts": await db.count_import_watch_seen(),
    }


@router.post("/watch/scan")
async def watch_scan():
    """Scan the watched folder now, regardless of the scan window."""
    return await import_watch.scan_once()
