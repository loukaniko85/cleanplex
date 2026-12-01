"""Unit tests for the anonymous Hayaa community-read client."""

from __future__ import annotations

import json

import httpx
import pytest

from cleanplex import hayaa


async def test_public_pull_posts_have_and_returns_views():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"views": {"abc": {"version": "v2", "claims": []}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await hayaa.public_pull({"abc": "v1"}, http=http, base_url="https://example.test")

    assert seen["path"] == "/api/v1/public/pull"
    assert seen["body"] == {"have": {"abc": "v1"}}
    assert result["views"]["abc"]["version"] == "v2"


async def test_public_pull_404_raises_unavailable():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(hayaa.PublicReadUnavailable):
            await hayaa.public_pull({"abc": "v1"}, http=http, base_url="https://example.test")


async def test_public_pull_429_raises_busy_with_retry_after():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "slow down"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(hayaa.HayaaBusy) as exc:
            await hayaa.public_pull({"abc": "v1"}, http=http, base_url="https://example.test")
    assert exc.value.retry_after == 12
