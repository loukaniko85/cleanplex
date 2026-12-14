"""HTTP routes for the WhenJumpScare fear-timestamp source."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ... import database as db
from ... import whenjumpscare
from ... import whenjumpscare_cache
from ...logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/api/jumpscares", tags=["jumpscares"])


def _runtime_warning(segments: list[dict], duration_ms: int) -> str | None:
    """Warn when a file's cues run past the title's runtime."""
    if duration_ms <= 0 or not segments:
        return None
    implied = max(seg["end_ms"] for seg in segments)
    if implied > duration_ms + 5_000:
        return (
            f"The file's last segment ends at {implied}ms but this title is "
            f"{duration_ms}ms long — it may be a different cut."
        )
    return None


async def _resolve_and_apply(job: dict) -> dict:
    """Match one library film to WhenJumpScare and apply its jump-scare markers.

    Matching always uses the site's own title search; the library's TMDB id is
    not required. A positive or negative match is stored so a full library
    check does not repeat the same lookup.
    """
    plex_guid = job["plex_guid"]
    title = job.get("title") or ""
    year = job.get("year")

    stored = await db.get_whenjumpscare_match(plex_guid)
    if stored and stored.get("matched") and stored.get("tmdb_id"):
        tmdb_id = str(stored["tmdb_id"])
        expected_title = str(stored.get("title") or title)
        expected_year = stored.get("year") or year
        matched_by = "saved title match"
    else:
        # The library TMDB id is not used: Plex metadata can be wrong or the
        # site may not index that id. Matching always goes through the site's
        # own title search.
        match = await whenjumpscare.get_client().match(title, year)
        if match is None:
            await db.upsert_whenjumpscare_match(plex_guid, "", "", None, False)
            return {
                "imported": 0,
                "scares": 0,
                "source": "",
                "title": title,
                "matched": False,
                "message": "WhenJumpScare has no film with that title and year.",
            }
        tmdb_id = match.tmdb_id
        expected_title = match.title
        expected_year = match.year
        matched_by = "title search"
        await db.upsert_whenjumpscare_match(
            plex_guid, tmdb_id, match.title, match.year, True
        )

    try:
        scares = await whenjumpscare_cache.get_scares(
            tmdb_id, expected_title=expected_title, expected_year=expected_year
        )
    except (whenjumpscare.WhenJumpScareNotFound, whenjumpscare.WhenJumpScareMismatch) as exc:
        # The search result has no movie page, or the page is for a different
        # title/year. That is a negative match, not a transient failure: store it
        # so the sweep does not retry it for seven days.
        await db.upsert_whenjumpscare_match(plex_guid, "", "", None, False)
        logger.info("No usable WhenJumpScare page for '%s': %s", title, exc)
        return {
            "imported": 0,
            "scares": 0,
            "source": "",
            "title": title,
            "matched": False,
            "message": "WhenJumpScare has no usable page for this film.",
        }
    except whenjumpscare.WhenJumpScareError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    base = {
        "title": title,
        "matched": True,
        "matched_title": expected_title,
        "matched_year": expected_year,
        "tmdb_id": tmdb_id,
        "matched_by": matched_by,
    }
    if not scares:
        return {
            **base,
            "imported": 0,
            "scares": 0,
            "source": "",
            "message": "WhenJumpScare lists no jumpscares for this film.",
        }

    segments = whenjumpscare.to_segments(scares)
    # Re-fetching replaces only this source's rows.
    await db.delete_segments_by_source_prefix(plex_guid, "whenjumpscare:")
    source = f"whenjumpscare:{tmdb_id}"
    imported = await db.insert_segments_bulk(
        plex_guid, title, segments, source
    )
    await db.merge_segments_for_guid(plex_guid)
    logger.info(
        "Imported %d jump-scare segment(s) for '%s' from WhenJumpScare (%s, %s)",
        imported,
        title,
        tmdb_id,
        matched_by,
    )
    return {
        **base,
        "imported": imported,
        "scares": len(scares),
        "source": source,
        "warning": _runtime_warning(segments, int(job.get("duration_ms") or 0)),
    }


@router.get("/library")
async def library(q: str = "", limit: int = 20):
    """Search library films; no TMDB id is required to appear here."""
    return {"films": await db.search_jumpscare_films(q, limit)}


_check_state: dict = {
    "running": False,
    "done": 0,
    "total": 0,
    "imported": 0,
    "matched": 0,
    "no_match": 0,
    "failed": 0,
    "current": "",
    "last_error": "",
}
_check_task: asyncio.Task | None = None


async def _run_library_check(limit: int) -> None:
    """Check every unchecked film in the background, one lookup at a time."""
    try:
        films = await db.list_movies_for_jumpscare_check(limit)
        _check_state.update(
            running=True,
            done=0,
            total=len(films),
            imported=0,
            matched=0,
            no_match=0,
            failed=0,
            current="",
            last_error="",
        )
        for index, row in enumerate(films, start=1):
            _check_state["current"] = row.get("title") or ""
            job = await db.get_scan_job_by_guid(row["plex_guid"])
            if job is not None:
                try:
                    result = await _resolve_and_apply(job)
                    if result.get("imported"):
                        _check_state["imported"] += int(result["imported"])
                    if result.get("matched"):
                        _check_state["matched"] += 1
                    else:
                        _check_state["no_match"] += 1
                except HTTPException as exc:
                    _check_state["failed"] += 1
                    _check_state["last_error"] = f"{row.get('title')}: {exc.detail}"
                except Exception as exc:  # noqa: BLE001 - one film must not stop the sweep
                    _check_state["failed"] += 1
                    _check_state["last_error"] = f"{row.get('title')}: {exc}"
                    logger.warning("Jump-scare check failed for %s: %s", row.get("title"), exc)
            _check_state["done"] = index
    except Exception as exc:  # noqa: BLE001 - the status page reports it
        _check_state["last_error"] = str(exc)
        logger.warning("Jump-scare library check stopped: %s", exc)
    finally:
        _check_state["running"] = False
        _check_state["current"] = ""


class CheckPayload(BaseModel):
    limit: int = 0


def _log_check_failure(task: asyncio.Task) -> None:
    """Retrieve a finished sweep's exception so it is logged, not leaked as unretrieved."""
    if not task.cancelled() and task.exception() is not None:
        logger.error("Jump-scare library check task failed: %r", task.exception())


@router.post("/library/check")
async def start_library_check(payload: CheckPayload):
    """Start the background title-match/apply sweep over the library."""
    global _check_task
    if _check_task is not None and not _check_task.done():
        return {"started": False, **_check_state}
    _check_task = asyncio.create_task(_run_library_check(payload.limit))
    _check_task.add_done_callback(_log_check_failure)
    return {"started": True, **_check_state}


@router.get("/library/check")
async def library_check_status():
    """Return progress of the background library check."""
    return _check_state


@router.post("/title/{plex_guid:path}")
async def fetch_jumpscares(plex_guid: str):
    """Fetch and apply WhenJumpScare's fear timestamps for one film.

    Matching is by the site's title search when the library has no TMDB id.
    Looked-up films are cached locally so repeat requests do not hit the site.
    """
    job = await db.get_scan_job_by_guid(plex_guid)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown title: {plex_guid}")

    if (job.get("media_type") or "movie") == "episode":
        raise HTTPException(
            status_code=409,
            detail="WhenJumpScare only indexes films, not TV episodes.",
        )

    return await _resolve_and_apply(job)
