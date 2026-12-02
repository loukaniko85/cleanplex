"""Integration tests for coverage and watched-import routes."""

from __future__ import annotations

import pytest

from cleanplex import database as db

pytestmark = pytest.mark.usefixtures("setup_db")


async def _job(guid: str, title: str) -> None:
    await db.upsert_scan_jobs_batch([{
        "plex_guid": guid, "title": title, "file_path": f"/movies/{guid}.mkv",
        "rating_key": guid, "library_id": "1", "library_title": "Movies",
        "media_type": "movie", "year": 2020,
    }])


async def test_coverage_counts_and_titles(http_client):
    await _job("g1", "Alpha")
    counts = (await http_client.get("/api/coverage/counts")).json()
    assert counts["missing"] == 1 and counts["total"] == 1
    titles = (await http_client.get("/api/coverage/titles?state=missing")).json()["titles"]
    assert [row["title"] for row in titles] == ["Alpha"]


async def test_resolve_rejects_oversized_batch(http_client):
    body = {"plex_guids": [f"g{i}" for i in range(51)], "sources": ["scan"]}
    resp = await http_client.post("/api/coverage/resolve", json=body)
    assert resp.status_code == 422


async def test_watch_status_returns_counts(http_client):
    body = (await http_client.get("/api/import/watch/status")).json()
    assert "directory" in body and "counts" in body
