"""Integration tests for the catalogue mirror status and refresh routes."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

pytestmark = pytest.mark.usefixtures("setup_db")


async def test_mirror_status_returns_counts_and_last_refresh(http_client):
    resp = await http_client.get("/api/videoskip/mirror")
    assert resp.status_code == 200
    body = resp.json()
    for key in ("videos", "skips", "last_refresh", "error", "skipdb_count"):
        assert key in body


async def test_manual_refresh_calls_both_catalogues(http_client):
    video_refresh = AsyncMock(return_value={"videos": 1, "skips": 2, "errors": []})
    skipdb_refresh = AsyncMock(return_value={"count": 3, "changed": 1, "error": ""})
    with patch(
        "cleanplex.web.routes.videoskip_routes.videoskip_catalog.refresh",
        video_refresh,
    ), patch(
        "cleanplex.web.routes.videoskip_routes.skipdb_catalog.refresh",
        skipdb_refresh,
    ):
        resp = await http_client.post("/api/videoskip/mirror/refresh")
    assert resp.status_code == 200
    assert resp.json()["videoskip"]["videos"] == 1
    assert resp.json()["skipdb"]["count"] == 3
    video_refresh.assert_awaited_once()
    skipdb_refresh.assert_awaited_once()
