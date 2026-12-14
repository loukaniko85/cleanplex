"""Direct player commands must not send the Plex token to arbitrary hosts.

Player addresses come from Plex session metadata; a public IP or a
public-looking hostname there would steer token-bearing requests off-LAN.
"""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from cleanplex.plex_client import PlexClient, _is_safe_client_address
from cleanplex.web.routes.segments import _is_allowed_image_path


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "192.168.1.10", "10.0.0.5", "172.16.0.2", "169.254.1.1", "100.64.1.2", "localhost", "my-tv", "tv.local", "host.lan"],
)
def test_safe_client_addresses(address):
    assert _is_safe_client_address(address) is True


@pytest.mark.parametrize(
    "address",
    ["", "8.8.8.8", "1.1.1.2", "evil.com", "attacker.example.net", "1.2.3.4@evil.com", "1.2.3.4/path", "1.2.3.4:32500", "not a host", "a..b", "-bad.local"],
)
def test_unsafe_client_addresses(address):
    assert _is_safe_client_address(address) is False


def test_header_token_variants_are_tried_before_query_token_variants():
    client = PlexClient("http://plex:32400", "tok123")
    variants = client._direct_variants("http://192.168.1.10:32500/player/playback/seek?offset=1", "cid")
    assert len(variants) == 4
    for url, headers in variants[:2]:
        assert "X-Plex-Token=" not in url
        assert headers.get("X-Plex-Token") == "tok123"
    for url, _headers in variants[2:]:
        assert "X-Plex-Token=tok123" in url


async def test_seek_never_sends_direct_commands_to_a_public_address():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, content=b"ok")

    client = PlexClient("http://plex:32400", "tok123")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with patch("cleanplex.plex_client.asyncio.to_thread", side_effect=Exception("proxy failed")):
        result = await client.seek("client-id", 30000, client_address="8.8.8.8", client_port=32500)
    assert result is False
    assert calls == []


@pytest.mark.parametrize(
    "path",
    [
        "/library/metadata/123/thumb/1699999999",
        "/library/metadata/123/thumb/1?X-Plex-Token=t",
        "/photo/:/transcode?width=96&height=96&url=https%3A%2F%2Fexample.com%2Fa.jpg",
        "/:/transcode?width=720&url=%2Flibrary%2Fmetadata%2F1%2Fthumb%2F1",
    ],
)
def test_allowed_image_paths(path):
    assert _is_allowed_image_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/library/sections/1/all",
        "/:/timeline?key=1",
        "/library/metadata/../server/token",
        "/library/metadata/%2e%2e/server",
        "https://evil.example/x.jpg",
        "//evil.example/x.jpg",
        "library/metadata/1/thumb/1",
    ],
)
def test_rejected_image_paths(path):
    assert _is_allowed_image_path(path) is False
