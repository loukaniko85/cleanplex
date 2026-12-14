"""Coverage command center: resolve missing segments through the available sources."""

from __future__ import annotations

from . import database as db
from . import skipdb_catalog
from .logger import get_logger

logger = get_logger(__name__)

MAX_RESOLVE = 50


async def resolve_titles(plex_guids: list[str], sources: list[str] | None = None) -> dict:
    """Try the requested sources for each title and return per-title outcomes."""
    if len(plex_guids) > MAX_RESOLVE:
        raise ValueError(f"At most {MAX_RESOLVE} titles can be resolved at once")
    wanted = set(sources or ["videoskip", "skipdb", "scan"])
    outcomes: list[dict] = []
    for guid in plex_guids:
        job = await db.get_scan_job_by_guid(guid)
        if job is None:
            outcomes.append({"plex_guid": guid, "ok": False, "error": "Unknown title"})
            continue
        actions: list[str] = []
        imported = 0
        if ("skipdb" in wanted and (job.get("media_type") or "movie") == "movie"
                and not await db.count_segments_by_source_prefix(guid, "skipdb:")):
            rows = await db.get_skipdb_segments(str(job.get("imdb_id") or ""))
            if rows:
                for row in rows:
                    imported += await db.insert_segments_bulk(
                        guid, job.get("title") or "", skipdb_catalog.segments_for_rows([row]),
                        f"skipdb:{row['id']}",
                    )
                actions.append("skipdb")
        if "videoskip" in wanted and await db.enqueue_videoskip_job(guid, job.get("title") or ""):
            actions.append("videoskip")
        if "scan" in wanted:
            # Batch resolve: jump the queue, but wait for the scan window (#252 levels).
            await db.set_force_scan(guid, db.FORCE_QUEUED)
            actions.append("scan")
        if imported:
            await db.merge_segments_for_guid(guid)
        outcomes.append({
            "plex_guid": guid, "ok": bool(actions), "actions": actions, "imported": imported,
            "error": "" if actions else "No source had data for this title",
        })
    return {"results": outcomes}


async def rebuild_videoskip_suggestion(guid: str) -> int:
    """Queue one title for VideoSkip without blocking the request."""
    job = await db.get_scan_job_by_guid(guid)
    if job is None:
        return 0
    return 1 if await db.enqueue_videoskip_job(guid, job.get("title") or "") else 0
