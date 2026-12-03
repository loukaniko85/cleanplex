"""Tests for system status, cache clearing and manual segment add."""

from __future__ import annotations

import pytest

from cleanplex import __version__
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
    assert "available_providers" in body["inference"]
    assert "hwaccels" in body["ffmpeg"]
    assert "queued" in body["queue"]
    assert "thumbnails" in body["cache"]
    assert body["cache"]["thumbnails"]["clearable"] is True
    assert body["cache"]["models"]["clearable"] is False
    assert body["cache"]["feedback"]["clearable"] is False


async def test_openapi_reports_the_package_version(http_client):
    resp = await http_client.get("/openapi.json")
    assert resp.status_code == 200
    assert resp.json()["info"]["version"] == __version__


async def test_system_status_lists_recent_scan_failures(http_client):
    await _job()
    await db.update_scan_job_status("g1", "failed", error_msg="ffmpeg exploded")
    resp = await http_client.get("/api/system/status")
    assert resp.status_code == 200
    failures = resp.json()["scans"]["recent_failures"]
    assert failures and failures[0]["error_msg"] == "ffmpeg exploded"


async def test_cache_clear_rejects_models(http_client):
    resp = await http_client.post("/api/system/cache/clear", json={"kind": "models"})
    assert resp.status_code == 422


async def test_reset_requires_confirmation(http_client):
    resp = await http_client.post("/api/system/reset/scans", json={"confirm": False})
    assert resp.status_code == 422


async def test_reset_scans_deletes_segments_and_returns_titles_to_pending(
    http_client, tmp_path, monkeypatch,
):
    monkeypatch.setenv("CLEANPLEX_DATA", str(tmp_path))
    await _job()
    await db.insert_segment("g1", "Film", 1000, 2000, labels="BUTTOCKS_EXPOSED")

    resp = await http_client.post("/api/system/reset/scans", json={"confirm": True})

    assert resp.status_code == 200
    assert await db.get_segments_for_guid("g1") == []
    job = await db.get_scan_job_by_guid("g1")
    assert job["status"] == "pending"


async def test_reset_models_deletes_downloaded_weights(http_client, tmp_path, monkeypatch):
    monkeypatch.setenv("CLEANPLEX_DATA", str(tmp_path))
    models = tmp_path / "models"
    models.mkdir()
    (models / "640m.onnx").write_bytes(b"weights")

    resp = await http_client.post("/api/system/reset/models", json={"confirm": True})

    assert resp.status_code == 200
    assert not (models / "640m.onnx").exists()


async def test_reset_is_refused_while_a_scan_is_running(http_client):
    await _job()
    await db.update_scan_job_status("g1", "scanning")

    resp = await http_client.post("/api/system/reset/scans", json={"confirm": True})

    assert resp.status_code == 409


async def test_cache_clear_rejects_feedback_frames(http_client):
    resp = await http_client.post("/api/system/cache/clear", json={"kind": "feedback"})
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


async def test_manual_segment_rejects_an_end_past_the_runtime(http_client):
    await _job()  # 60_000 ms long
    resp = await http_client.post("/api/segments/add", json={
        "plex_guid": "g1", "start_ms": 50_000, "end_ms": 90_000,
        "category": "nudity", "severity": "high", "action": "skip",
    })
    assert resp.status_code == 422
    assert "past the end" in resp.json()["detail"]
