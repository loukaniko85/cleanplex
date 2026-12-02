"""Tests for system status, cache clearing and manual segment add."""

from __future__ import annotations

import pytest

from cleanplex import database as db

pytestmark = pytest.mark.usefixtures("setup_db")


async def _job(guid: str = "g1", title: str = "Film") -> None:
    await db.upsert_scan_jobs_batch([{
        "plex_guid": guid, "title": title, "file_path": f"/movies/{guid}.mkv",
        "rating_key": guid, "library_id": "1", "library_title": "Movies",
        "media_type": "movie", "year": 2020, "duration_ms": 60_000,
    }])


async def test_system_status_reports_provider_queue_and_cache(http_client):
    resp = await http_client.get("/api/system/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "active_provider" in body["inference"]
    assert "queued" in body["queue"]
    assert "thumbnails" in body["cache"]


async def test_cache_clear_rejects_models(http_client):
    resp = await http_client.post("/api/system/cache/clear", json={"kind": "models"})
    assert resp.status_code == 422


async def test_cache_clear_accepts_thumbnails(http_client):
    resp = await http_client.post("/api/system/cache/clear", json={"kind": "thumbnails"})
    assert resp.status_code == 200
    assert "thumbnails" in resp.json()


async def test_manual_segment_add(http_client):
    await _job()
    resp = await http_client.post("/api/segments/add", json={
        "plex_guid": "g1", "start_ms": 1000, "end_ms": 2000,
        "category": "nudity", "severity": "high", "action": "skip",
    })
    assert resp.status_code == 200
    stored = await db.get_segments_for_guid("g1")
    assert any(s["source"] == "manual" for s in stored)


async def test_manual_segment_rejects_bad_range(http_client):
    await _job()
    resp = await http_client.post("/api/segments/add", json={
        "plex_guid": "g1", "start_ms": 2000, "end_ms": 1000,
        "category": "nudity", "severity": "high", "action": "skip",
    })
    assert resp.status_code == 422
