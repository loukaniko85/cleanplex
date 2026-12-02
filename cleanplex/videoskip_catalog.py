"""Local mirror of the VideoSkip Exchange catalogue.

The Exchange has no API and is rate-limited, so the mirror walks its public
index one request per second and stores the result locally. The mirror is
refreshed by the container supervisor; matching reads the local rows first and
falls back to the live client only when the mirror has no candidate.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

from . import database as db
from . import videoskip
from .logger import get_logger

logger = get_logger(__name__)

LETTERS = [chr(code) for code in range(ord("A"), ord("Z") + 1)] + ["misc"]
_BROWSE_VIDEO_RE = re.compile(r'href="/exchange/videos/(\d+)/"', re.I)
DEFAULT_REFRESH_HOURS = 24


def parse_browse_page(page: str) -> list[str]:
    """Return the video ids linked from one alphabetical browse page."""
    seen: set[str] = set()
    ids: list[str] = []
    for match in _BROWSE_VIDEO_RE.finditer(page):
        video_id = match.group(1)
        if video_id not in seen:
            seen.add(video_id)
            ids.append(video_id)
    return ids


def _video_from_row(row: dict, skips: list[dict]) -> videoskip.VideoRef:
    return videoskip.VideoRef(
        video_id=str(row["video_id"]),
        title=str(row.get("title") or ""),
        year=row.get("year"),
        series=str(row.get("series") or ""),
        season=row.get("season"),
        episode=row.get("episode"),
        imdb_id=str(row.get("imdb_id") or ""),
        content_rating=str(row.get("content_rating") or ""),
        skip_files=tuple(
            videoskip.SkipFileRef(
                skip_id=str(skip["skip_id"]),
                author=str(skip.get("author") or ""),
                uploaded=str(skip.get("uploaded") or ""),
                filters=str(skip.get("filters") or ""),
                downloads=int(skip.get("downloads") or 0),
            )
            for skip in skips
        ),
    )


async def refresh(client: videoskip.VideoSkipClient | None = None) -> dict:
    """Walk the index, video pages and skip files, then upsert changed rows."""
    client = client or videoskip.get_client()
    started = datetime.now(timezone.utc).isoformat()
    video_ids: list[str] = []
    errors: list[str] = []
    for letter in LETTERS:
        try:
            response = await client._request(f"/browsevideos/{letter}/")
            video_ids.extend(parse_browse_page(response.text))
        except Exception as exc:  # noqa: BLE001 - one bad page must not stop the mirror
            errors.append(f"{letter}: {exc}")

    seen: set[str] = set()
    changed_videos = changed_skips = 0
    for video_id in video_ids:
        if video_id in seen:
            continue
        seen.add(video_id)
        try:
            video = await client.get_video(video_id)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"video {video_id}: {exc}")
            continue
        if await db.upsert_catalog_video(video_id, {
            "title": video.title, "year": video.year, "series": video.series,
            "season": video.season, "episode": video.episode,
            "imdb_id": video.imdb_id, "content_rating": video.content_rating,
        }):
            changed_videos += 1
        for skip in video.skip_files:
            existing = await db.get_catalog_skip(skip.skip_id)
            if existing and all(str(existing.get(field) or "") == str(value or "") for field, value in (
                ("author", skip.author), ("uploaded", skip.uploaded),
                ("filters", skip.filters), ("downloads", skip.downloads),
            )):
                continue
            try:
                _filename, body = await client.download_skip(skip.skip_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"skip {skip.skip_id}: {exc}")
                continue
            if await db.upsert_catalog_skip(skip.skip_id, video_id, {
                "author": skip.author, "uploaded": skip.uploaded,
                "filters": skip.filters, "downloads": skip.downloads,
            }, body):
                changed_skips += 1

    counts = await db.count_catalog_rows()
    await db.set_catalog_state("last_refresh", started)
    await db.set_catalog_state("last_error", "; ".join(errors[:3]))
    result = {
        **counts,
        "changed_videos": changed_videos,
        "changed_skips": changed_skips,
        "last_refresh": started,
        "errors": errors[:20],
    }
    if errors:
        logger.warning("VideoSkip catalogue refresh finished with %d error(s): %s",
                       len(errors), errors[0])
    else:
        logger.info("VideoSkip catalogue refreshed: %d videos, %d skips",
                    counts["videos"], counts["skips"])
    return result


async def find_candidates(
    *,
    media_type: str,
    title: str,
    year: int | None = None,
    season: int | None = None,
    episode: int | None = None,
    imdb_id: str = "",
    limit: int = 4,
) -> list[videoskip.VideoRef]:
    """Return locally mirrored candidates ranked exactly like live results."""
    scored: list[tuple[int, dict]] = []
    for row in await db.iter_catalog_videos():
        video = _video_from_row(row, [])
        value = videoskip.score_match(
            video, media_type=media_type, title=title, year=year,
            season=season, episode=episode, imdb_id=imdb_id,
        )
        if value is not None:
            scored.append((value, row))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    result: list[videoskip.VideoRef] = []
    for _value, row in scored[: max(limit * 2, limit)]:
        skips = await db.get_catalog_skips_for_video(str(row["video_id"]))
        if not skips:
            continue
        result.append(_video_from_row(row, skips))
        if len(result) >= limit:
            break
    return result


async def get_skip_body(skip_id: str) -> str | None:
    """Return a mirrored `.skp` body, or None when it has not been cached."""
    return await db.get_catalog_skip_body(skip_id)


async def _refresh_due(hours: int) -> bool:
    """True when the last successful refresh is older than the interval."""
    last = await db.get_catalog_state("last_refresh", "")
    if not last:
        return True
    try:
        stamp = datetime.fromisoformat(last.replace("Z", "+00:00"))
    except ValueError:
        return True
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - stamp).total_seconds() >= hours * 3600


async def catalog_supervisor(stop: asyncio.Event) -> None:
    """Refresh when stale, then on the configured interval."""
    import os

    if os.environ.get("CLEANPLEX_CATALOG_MIRROR", "1").strip().lower() in ("0", "false", "no"):
        logger.info("VideoSkip catalogue mirror disabled (CLEANPLEX_CATALOG_MIRROR=0)")
        return
    hours = max(1, int(os.environ.get("CLEANPLEX_CATALOG_REFRESH_HOURS", "24")))
    while not stop.is_set():
        if await _refresh_due(hours):
            try:
                await refresh()
            except Exception as exc:  # noqa: BLE001 - never take the app down
                logger.warning("VideoSkip catalogue refresh failed: %s", exc)
                await db.set_catalog_state("last_error", str(exc))
        try:
            await asyncio.wait_for(stop.wait(), hours * 3600)
        except asyncio.TimeoutError:
            pass
