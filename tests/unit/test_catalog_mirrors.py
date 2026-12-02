"""Unit tests for the local catalogue mirrors (VideoSkip, SkipDB, WhenJumpScare)."""

from __future__ import annotations

import json

from cleanplex import database as db
from cleanplex import skipdb_catalog
from cleanplex import videoskip_catalog


def test_parse_browse_page_extracts_video_ids():
    page = (
        '<a href="/exchange/videos/442/">Movie (2011)</a>'
        '<a href="/exchange/videos/8384/">Other</a>'
    )
    assert videoskip_catalog.parse_browse_page(page) == ["442", "8384"]


def test_parse_skipdb_dump_keeps_only_approved_positive_segments():
    payload = {
        "segments": [
            {
                "id": "a1",
                "imdb_id": "tt0903747",
                "title": "Breaking Bad",
                "media_type": "series",
                "season": 1,
                "episode": 1,
                "segment_type": "intro",
                "status": "approved",
                "score": 12,
                "start_ms": 61000,
                "end_ms": 91000,
                "updated_at": 10,
            },
            {
                "id": "a2",
                "imdb_id": "tt0903747",
                "title": "Breaking Bad",
                "media_type": "series",
                "season": 1,
                "episode": 1,
                "segment_type": "intro",
                "status": "pending",
                "score": 3,
                "start_ms": 62000,
                "end_ms": 92000,
                "updated_at": 11,
            },
            {
                "id": "a3",
                "imdb_id": "tt0903747",
                "title": "Breaking Bad",
                "media_type": "series",
                "season": 1,
                "episode": 1,
                "segment_type": "intro",
                "status": "approved",
                "score": 0,
                "start_ms": 63000,
                "end_ms": 93000,
                "updated_at": 12,
            },
        ]
    }
    rows = skipdb_catalog.parse_dump(payload)
    assert [row["id"] for row in rows] == ["a1"]
    assert rows[0]["category"] == "commercial"
    assert rows[0]["action"] == "skip"


async def test_upsert_catalog_skip_keeps_unchanged_body(setup_db):
    first = await db.upsert_catalog_skip(
        "12", "442", {"filters": "Adults", "downloads": 2}, "cut 1-2"
    )
    second = await db.upsert_catalog_skip(
        "12", "442", {"filters": "Adults", "downloads": 2}, "cut 1-2"
    )
    assert first is True
    assert second is False
    assert await db.get_catalog_skip_body("12") == "cut 1-2"


async def test_count_catalog_rows_starts_at_zero(setup_db):
    assert await db.count_catalog_rows() == {"videos": 0, "skips": 0}


async def test_whenjumpscare_cache_round_trip(setup_db):
    assert await db.get_whenjumpscare_cache("550") is None
    await db.upsert_whenjumpscare_cache(
        "550", [{"start_ms": 1000, "severity": "high", "timestamp": "00:00:01"}]
    )
    cached = await db.get_whenjumpscare_cache("550")
    assert cached is not None
    assert cached["scares"][0]["start_ms"] == 1000


def test_family_of_source_excludes_videoskip_and_skipdb():
    from cleanplex.hayaa_sync.models import FAMILY_OF_SOURCE

    assert "videoskip" not in FAMILY_OF_SOURCE
    assert "skipdb" not in FAMILY_OF_SOURCE


def test_parse_skipdb_dump_ignores_malformed_rows():
    payload = {"segments": [
        {"id": "bad", "status": "approved", "score": 1, "start_ms": "x", "end_ms": 2},
        {"id": "ok", "status": "approved", "score": 1, "start_ms": 1, "end_ms": 2},
    ]}
    assert [row["id"] for row in skipdb_catalog.parse_dump(payload)] == ["ok"]


async def test_videoskip_refresh_skips_unchanged_download(setup_db):
    from types import SimpleNamespace
    from cleanplex import videoskip

    class FakeClient:
        def __init__(self):
            self.downloads = 0
            self.video = videoskip.VideoRef(
                video_id="442", title="Movie", year=2011, imdb_id="tt1",
                skip_files=(videoskip.SkipFileRef(skip_id="12", author="A",
                                                  filters="Adults", downloads=1),),
            )

        async def _request(self, path):
            return SimpleNamespace(text='<a href="/exchange/videos/442/">Movie</a>')

        async def get_video(self, video_id):
            return self.video

        async def download_skip(self, skip_id):
            self.downloads += 1
            return "x.skp", "00:00:01,000 --> 00:00:02,000\nCategory: other\n"

    client = FakeClient()
    await videoskip_catalog.refresh(client)
    assert client.downloads == 1
    await videoskip_catalog.refresh(client)
    assert client.downloads == 1


async def test_refresh_due_uses_last_refresh(setup_db):
    from datetime import datetime, timezone
    assert await videoskip_catalog._refresh_due(24) is True
    await db.set_catalog_state("last_refresh", datetime.now(timezone.utc).isoformat())
    assert await videoskip_catalog._refresh_due(24) is False
