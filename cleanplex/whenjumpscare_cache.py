"""Bounded on-demand cache for WhenJumpScare lookups.

The site's terms allow on-demand lookups but forbid bulk redistribution, so
this module never walks its catalogue. It stores only the movies Cleanplex has
actually been asked about, and expires each entry after a few days.
"""

from __future__ import annotations

from datetime import datetime, timezone

from . import database as db
from . import whenjumpscare
from .logger import get_logger

logger = get_logger(__name__)

DEFAULT_TTL_DAYS = 7


def _is_fresh(fetched_at: str, ttl_days: int) -> bool:
    try:
        stamp = datetime.fromisoformat(str(fetched_at).replace("Z", "+00:00"))
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - stamp).total_seconds() < ttl_days * 86400


async def get_scares(
    tmdb_id: str,
    client: whenjumpscare.WhenJumpScareClient | None = None,
    ttl_days: int = DEFAULT_TTL_DAYS,
    expected_title: str = "",
    expected_year: int | None = None,
) -> list[whenjumpscare.Jumpscare]:
    """Return cached scares when fresh, otherwise fetch one movie and cache it."""
    cached = await db.get_whenjumpscare_cache(tmdb_id)
    if cached and _is_fresh(cached["fetched_at"], ttl_days):
        return [
            whenjumpscare.Jumpscare(
                start_ms=int(item["start_ms"]),
                severity=str(item.get("severity") or "low"),
                timestamp=str(item.get("timestamp") or ""),
            )
            for item in cached["scares"]
        ]

    client = client or whenjumpscare.get_client()
    scares = await client.find_movie(
        tmdb_id, expected_title=expected_title, expected_year=expected_year
    )
    await db.upsert_whenjumpscare_cache(
        tmdb_id,
        [
            {"start_ms": scare.start_ms, "severity": scare.severity,
             "timestamp": scare.timestamp}
            for scare in scares
        ],
    )
    return scares
