"""Coverage command center routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ... import coverage
from ... import database as db

router = APIRouter(prefix="/api/coverage", tags=["coverage"])


class ResolvePayload(BaseModel):
    plex_guids: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=lambda: ["videoskip", "skipdb", "scan"])


@router.get("/counts")
async def coverage_counts():
    """Return coverage counts by state."""
    return await db.get_coverage_counts()


@router.get("/titles")
async def coverage_titles(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    library_id: str | None = None,
    state: str | None = None,
    q: str | None = None,
):
    """Return one paginated coverage row per title."""
    return {"titles": await db.get_coverage_titles(limit, offset, library_id, state, q)}


@router.post("/resolve")
async def resolve_coverage(payload: ResolvePayload):
    """Run the requested sources for a bounded batch of titles."""
    try:
        return await coverage.resolve_titles(payload.plex_guids, payload.sources)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
