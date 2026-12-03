"""Tests for coverage states, priority scores and the watched importer."""

from __future__ import annotations

import time
from pathlib import Path

from cleanplex import database as db
from cleanplex import import_watch


async def _job(guid: str, title: str, *, year: int = 2020, viewed: int = 0,
               imdb: str = "") -> None:
    await db.upsert_scan_jobs_batch([{
        "plex_guid": guid, "title": title, "file_path": f"/movies/{guid}.mkv",
        "rating_key": guid, "library_id": "1", "library_title": "Movies",
        "media_type": "movie", "year": year, "imdb_id": imdb,
        "last_viewed_at": viewed,
    }])


async def test_coverage_counts_split_local_and_missing(setup_db):
    await _job("g1", "With Segments")
    await _job("g2", "Without Segments")
    await db.insert_segments_bulk("g1", "With Segments", [{
        "start_ms": 1000, "end_ms": 2000, "category": "nudity",
        "severity": "high", "action": "skip", "channel": "both",
    }], "scanner")
    counts = await db.get_coverage_counts()
    assert counts["local"] == 1
    assert counts["missing"] == 1


async def test_priority_prefers_recently_watched(setup_db):
    now = int(time.time())
    await _job("recent", "Recent", viewed=now)
    await _job("old", "Old", viewed=now - 90 * 86400)
    await db.refresh_priority_scores(now)
    assert (await db.get_scan_job_by_guid("recent"))["priority"] == 600
    assert (await db.get_scan_job_by_guid("old"))["priority"] == 300


async def test_watched_folder_imports_once_and_moves_file(setup_db, tmp_path, monkeypatch):
    monkeypatch.setenv("CLEANPLEX_IMPORT_ROOT", str(tmp_path))
    await _job("g1", "Film", year=2020)
    await db.set_setting("import_watch_dir", str(tmp_path))
    source = tmp_path / "Film (2020).skp"
    source.write_text("0:00:10.00 --> 0:00:12.00\nNudity 2 (test)\n", encoding="utf-8")

    first = await import_watch.scan_once()
    assert first["imported"] >= 1
    assert not source.exists()
    assert (tmp_path / "done" / source.name).exists()

    second = await import_watch.scan_once()
    assert second["imported"] == 0


async def test_watched_folder_is_created_when_missing(setup_db, tmp_path, monkeypatch):
    monkeypatch.setenv("CLEANPLEX_IMPORT_ROOT", str(tmp_path))
    folder = tmp_path / "import"
    await db.set_setting("import_watch_dir", str(folder))

    result = await import_watch.scan_once()

    assert result["enabled"] is True
    assert folder.is_dir()


async def test_coverage_titles_filter_and_state(setup_db):
    await _job("g1", "Alpha")
    await _job("g2", "Beta")
    await db.insert_segments_bulk("g1", "Alpha", [{
        "start_ms": 1000, "end_ms": 2000, "category": "nudity",
        "severity": "high", "action": "skip", "channel": "both",
    }], "scanner")
    rows = await db.get_coverage_titles(state="local")
    assert [row["title"] for row in rows] == ["Alpha"]
    assert rows[0]["coverage_state"] == "local"
