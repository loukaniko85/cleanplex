"""Local mirror of SkipDB's open intro/recap/outro/preview dataset.

SkipDB publishes a daily JSON dump intended for mirrors. Only approved rows
with a positive score are imported; the timings become `commercial` skip
segments, never Hayaa observations.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone

import httpx

from . import database as db
from .logger import get_logger

logger = get_logger(__name__)

DUMP_URL = os.environ.get(
    "CLEANPLEX_SKIPDB_DUMP_URL",
    "https://github.com/SkipDB-TV/skipdb/releases/download/data-latest/skipdb-dump.json",
)
MAX_DUMP_BYTES = 32 * 1024 * 1024
DEFAULT_REFRESH_HOURS = 24
DAILY_APPLY_LIMIT = 200


def parse_dump(payload: dict) -> list[dict]:
    """Return approved, positively scored SkipDB rows as Cleanplex segments."""
    rows: list[dict] = []
    for item in payload.get("segments") or []:
        if not isinstance(item, dict):
            continue
        if item.get("status") != "approved" or int(item.get("score") or 0) <= 0:
            continue
        if item.get("start_ms") is None or item.get("end_ms") is None:
            continue
        try:
            start_ms, end_ms = int(item["start_ms"]), int(item["end_ms"])
            score = int(item.get("score") or 0)
        except (TypeError, ValueError):
            continue
        rows.append({
            "id": str(item.get("id") or ""),
            "imdb_id": str(item.get("imdb_id") or ""),
            "title": str(item.get("title") or ""),
            "media_type": str(item.get("media_type") or ""),
            "season": item.get("season"),
            "episode": item.get("episode"),
            "segment_type": str(item.get("segment_type") or ""),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "score": score,
            "updated_at": str(item.get("updated_at") or ""),
            "category": "commercial",
            "severity": "minimal",
            "action": "skip",
            "channel": "both",
            "labels": str(item.get("segment_type") or "skipdb"),
        })
    return rows


async def refresh(client: httpx.AsyncClient | None = None) -> dict:
    """Download the daily dump and upsert rows changed since the last refresh."""
    owns = client is None
    client = client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    started = datetime.now(timezone.utc).isoformat()
    try:
        # Stream the dump in with a running cap so a huge/hostile body is
        # rejected as it arrives instead of after being buffered whole.
        body = bytearray()
        async with client.stream("GET", DUMP_URL) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_DUMP_BYTES:
                    raise ValueError("SkipDB dump is unexpectedly large")
        rows = parse_dump(json.loads(bytes(body)))
        last_sync = await db.get_skipdb_state("last_sync", "")
        changed = 0
        for row in rows:
            if last_sync and row["updated_at"] and row["updated_at"] <= last_sync:
                continue
            if await db.upsert_skipdb_segment(row):
                changed += 1
        count = await db.count_skipdb_rows()
        await db.set_skipdb_state("last_sync", started)
        await db.set_skipdb_state("last_error", "")
        await db.set_skipdb_state("count", str(count))
        logger.info("SkipDB mirror refreshed: %d row(s), %d changed", count, changed)
        return {"count": count, "changed": changed, "last_refresh": started, "error": ""}
    except Exception as exc:  # noqa: BLE001 - mirror failure must not break startup
        await db.set_skipdb_state("last_error", str(exc))
        logger.warning("SkipDB mirror refresh failed: %s", exc)
        return {"count": await db.count_skipdb_rows(), "changed": 0,
                "last_refresh": started, "error": str(exc)}
    finally:
        if owns:
            await client.aclose()


def segments_for_rows(rows: list[dict]) -> list[dict]:
    """Convert SkipDB rows to normalized segments for insert_segments_bulk."""
    return [{
        "start_ms": row["start_ms"],
        "end_ms": row["end_ms"],
        "category": row["category"],
        "severity": row["severity"],
        "action": row["action"],
        "channel": row["channel"],
        "labels": row["labels"],
    } for row in rows]


async def apply_matches(limit: int = DAILY_APPLY_LIMIT) -> int:
    """Apply mirrored SkipDB timings to titles that do not have them yet."""
    jobs = await db.get_scan_jobs_missing_source("skipdb:", limit)
    applied = 0
    for job in jobs:
        imdb_id = str(job.get("imdb_id") or "")
        if not imdb_id:
            continue
        # scan_jobs carries no season/episode columns, so only films can be
        # matched safely by IMDb id today. Episode matching needs a future
        # schema field; applying a series row to an arbitrary episode would cut
        # the wrong minutes.
        if (job.get("media_type") or "movie") != "movie":
            continue
        rows = await db.get_skipdb_segments(imdb_id)
        if not rows:
            continue
        for row in rows:
            applied += await db.insert_segments_bulk(
                job["plex_guid"], job.get("title") or "",
                segments_for_rows([row]), f"skipdb:{row['id']}",
            )
        await db.merge_segments_for_guid(job["plex_guid"])
    if applied:
        logger.info("SkipDB mirror applied %d segment(s)", applied)
    return applied


async def skipdb_supervisor(stop: asyncio.Event) -> None:
    """Refresh SkipDB at startup and on the configured interval."""
    if os.environ.get("CLEANPLEX_SKIPDB_MIRROR", "1").strip().lower() in ("0", "false", "no"):
        logger.info("SkipDB mirror disabled (CLEANPLEX_SKIPDB_MIRROR=0)")
        return
    hours = max(1, int(os.environ.get("CLEANPLEX_SKIPDB_REFRESH_HOURS", "24")))
    while not stop.is_set():
        try:
            await refresh()
            await apply_matches()
        except Exception as exc:  # noqa: BLE001 - a mirror error must not stop the app
            logger.warning("SkipDB mirror job failed: %s", exc)
            await db.set_skipdb_state("last_error", str(exc))
        try:
            await asyncio.wait_for(stop.wait(), hours * 3600)
        except asyncio.TimeoutError:
            pass
