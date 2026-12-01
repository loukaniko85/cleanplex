"""Unit tests for the read-only Hayaa sync path."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from cleanplex import database as db
from cleanplex import hayaa_sync
from cleanplex.hayaa_sync.models import ApplyCounts, SyncResult, SyncTitle
from cleanplex.hayaa_sync.puller import HayaaPuller
from cleanplex.hayaa_sync.service import HayaaSyncService


class _Pusher:
    def __init__(self):
        self.describe = AsyncMock(side_effect=AssertionError("describe must not run"))
        self.push = AsyncMock(side_effect=AssertionError("push must not run"))
        self.prove = AsyncMock(side_effect=AssertionError("prove must not run"))


async def test_public_sync_pulls_and_applies_without_writing(setup_db):
    title = SyncTitle(plex_guid="g1", version_id=1, title="Film", duration_ms=60_000)
    puller = MagicMock()
    puller.pull_public = AsyncMock(return_value=["g1"])
    applier = MagicMock()
    applier.apply_titles = AsyncMock(return_value=ApplyCounts(applied=1))
    applier.check_disagreement = AsyncMock()
    service = HayaaSyncService(
        content_keys=MagicMock(resolve_live=AsyncMock(return_value={title.content_key or "k1": title})),
        pusher=_Pusher(),
        puller=puller,
        applier=applier,
    )

    result = await service._run_public_sync(manual=True)

    assert result["error"] == ""
    puller.pull_public.assert_awaited_once()
    applier.apply_titles.assert_awaited_once()


async def test_public_pull_stages_claims(setup_db):
    await db.upsert_scan_job(
        plex_guid="g1", title="Film", file_path="/movies/film.mkv",
        rating_key="1", library_id="1", library_title="Movies",
        media_type="movie", duration_ms=60_000,
    )
    title = SyncTitle(plex_guid="g1", version_id=0, title="Film", duration_ms=60_000)
    reply = {"views": {"k1": {"version": "v2", "claims": [{
        "claim_id": "c1", "start": 10, "end": 12, "labels": ["FEMALE_BREAST_EXPOSED"],
        "status": "accepted", "basis": "both", "category": "nudity",
        "severity": "high", "machine": {"nudenet": 0.9},
        "supporters": 2, "rejecters": 0,
    }]}}}

    async def fake_public_pull(have):
        assert have == {"k1": ""}
        return reply

    puller = HayaaPuller(MagicMock())
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("cleanplex.hayaa_sync.puller.hayaa.public_pull", fake_public_pull)
        changed = await puller.pull_public({"k1": title}, {}, SyncResult(manual=True))
    assert changed == ["g1"]
    claims = await db.get_hayaa_claims(["g1"])
    assert claims[0]["claim_id"] == "c1"


async def test_public_read_default_is_on(setup_db):
    await db.init_db()
    assert await db.get_setting("hayaa_public_read", "1") == "1"
    assert hayaa_sync is not None
