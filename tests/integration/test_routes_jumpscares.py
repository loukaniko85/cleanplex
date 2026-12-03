"""Integration tests for the WhenJumpScare import route."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from cleanplex import database as db
from cleanplex import whenjumpscare

pytestmark = pytest.mark.usefixtures("setup_db")


async def _film(plex_guid: str = "film-1", tmdb_id: str = "138843", media_type: str = "movie"):
    await db.upsert_scan_job(
        plex_guid=plex_guid,
        title="The Conjuring",
        file_path="/movies/conjuring.mkv",
        rating_key="1",
        library_id="1",
        library_title="Movies",
        media_type=media_type,
        tmdb_id=tmdb_id,
        duration_ms=6_720_000,
    )


class _FakeClient:
    def __init__(self, scares, match=whenjumpscare.SearchMatch("138843", "The Conjuring", None)):
        self.find_movie = AsyncMock(return_value=scares)
        self.match = AsyncMock(return_value=match)


async def test_library_search_includes_films_without_a_tmdb_id(http_client):
    await _film("film-1", "138843")
    await _film("film-2", "")
    await _film("film-3", "999", media_type="episode")

    resp = await http_client.get("/api/jumpscares/library?q=Conjuring")

    assert resp.status_code == 200
    films = resp.json()["films"]
    assert {f["plex_guid"] for f in films} == {"film-1", "film-2"}
    assert all(f["cached"] == 0 and f["segments"] == 0 for f in films)


async def test_library_search_reports_cached_and_imported_state(http_client):
    await _film("film-1", "138843")
    await db.upsert_whenjumpscare_match("film-1", "138843", "The Conjuring", None, True)
    await db.upsert_whenjumpscare_cache("138843", [])
    await db.insert_segments_bulk(
        "film-1", "The Conjuring",
        [{"start_ms": 1000, "end_ms": 2000, "category": "fear",
          "severity": "high", "action": "skip", "channel": "both"}],
        "whenjumpscare:138843",
    )

    resp = await http_client.get("/api/jumpscares/library?q=Conjuring")

    films = resp.json()["films"]
    assert films[0]["cached"] == 1
    assert films[0]["segments"] == 1


async def test_library_check_runs_in_the_background(http_client):
    await _film()
    fake = _FakeClient([
        whenjumpscare.Jumpscare(start_ms=100_000, severity="high", timestamp="00:01:40")
    ])
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        started = await http_client.post(
            "/api/jumpscares/library/check", json={"limit": 1}
        )
        assert started.json()["started"] is True
        status = started.json()
        for _ in range(40):
            status = (await http_client.get("/api/jumpscares/library/check")).json()
            if not status["running"] and status["done"]:
                break
            await asyncio.sleep(0.05)

    assert status["running"] is False
    assert status["done"] == 1
    assert status["imported"] == 1
    assert len(await db.get_segments_for_guid("film-1")) == 1


async def test_fetch_jumpscares_applies_jumpscare_segments(http_client):
    await _film()
    scares = [
        whenjumpscare.Jumpscare(start_ms=216_000, severity="low", timestamp="00:03:36"),
        whenjumpscare.Jumpscare(start_ms=2_438_000, severity="high", timestamp="00:40:38"),
    ]
    fake = _FakeClient(scares)
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 200
    body = resp.json()
    assert body["scares"] == 2
    assert body["imported"] == 2
    fake.find_movie.assert_awaited_once_with(
        "138843", expected_title="The Conjuring", expected_year=None
    )

    stored = await db.get_segments_for_guid("film-1")
    assert {s["category"] for s in stored} == {"jumpscare"}
    assert {s["source"] for s in stored} == {"whenjumpscare:138843"}
    assert sorted(s["start_ms"] for s in stored) == [
        216_000 - whenjumpscare.WINDOW_BEFORE_MS,
        2_438_000 - whenjumpscare.WINDOW_BEFORE_MS,
    ]


async def test_fetch_jumpscares_replaces_a_previous_fetch(http_client):
    await _film()
    fake = _FakeClient([
        whenjumpscare.Jumpscare(start_ms=100_000, severity="low", timestamp="00:01:40")
    ])
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        await http_client.post("/api/jumpscares/title/film-1")
        await http_client.post("/api/jumpscares/title/film-1")

    assert len(await db.get_segments_for_guid("film-1")) == 1


async def test_fetch_jumpscares_falls_back_to_title_search_without_a_tmdb_id(http_client):
    await _film(tmdb_id="")
    match = whenjumpscare.SearchMatch("138843", "The Conjuring", 2013)
    fake = _FakeClient(
        [whenjumpscare.Jumpscare(start_ms=100_000, severity="high", timestamp="00:01:40")],
        match=match,
    )
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 200
    assert resp.json()["matched_by"] == "title search"
    assert resp.json()["imported"] == 1
    fake.match.assert_awaited_once_with("The Conjuring", None)


async def test_fetch_jumpscares_reports_when_title_search_has_no_match(http_client):
    await _film(tmdb_id="")
    fake = _FakeClient([], match=None)
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 200
    assert resp.json()["matched"] is False
    assert resp.json()["imported"] == 0


async def test_fetch_jumpscares_records_a_missing_site_page_as_no_match(http_client):
    await _film()
    fake = _FakeClient([])
    fake.find_movie.side_effect = whenjumpscare.WhenJumpScareNotFound(
        "WhenJumpScare has no page for that id."
    )
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=fake,
    ):
        resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 200
    assert resp.json()["matched"] is False
    assert resp.json()["imported"] == 0
    assert (await db.get_whenjumpscare_match("film-1"))["matched"] == 0


async def test_fetch_jumpscares_rejects_episodes(http_client):
    await _film(media_type="episode")

    resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 409
    assert "films" in resp.json()["detail"]


async def test_fetch_jumpscares_reports_an_empty_list(http_client):
    await _film()
    with patch(
        "cleanplex.web.routes.jumpscare_routes.whenjumpscare.get_client",
        return_value=_FakeClient([]),
    ):
        resp = await http_client.post("/api/jumpscares/title/film-1")

    assert resp.status_code == 200
    assert resp.json()["imported"] == 0
    assert "no jumpscares" in resp.json()["message"].lower()
