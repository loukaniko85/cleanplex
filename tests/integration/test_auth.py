"""Optional HTTP Basic authentication for the admin UI and API."""

from __future__ import annotations

import base64

import httpx
import pytest

from cleanplex.web.app import create_app


def _basic(user: str, password: str) -> dict[str, str]:
    raw = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {raw}"}


async def test_auth_rejects_missing_and_accepts_valid(monkeypatch, setup_db):
    monkeypatch.setenv("CLEANPLEX_AUTH_USER", "admin")
    monkeypatch.setenv("CLEANPLEX_AUTH_PASSWORD", "s3cret")
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        health = await client.get("/api/health")
        assert health.status_code == 200
        denied = await client.get("/api/settings")
        assert denied.status_code == 401
        assert "Basic" in denied.headers["www-authenticate"]
        wrong = await client.get("/api/settings", headers=_basic("admin", "nope"))
        assert wrong.status_code == 401
        ok = await client.get("/api/settings", headers=_basic("admin", "s3cret"))
        assert ok.status_code == 200
        assert ok.headers["x-frame-options"] == "DENY"
        assert ok.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'self'" in ok.headers["content-security-policy"]


async def test_auth_password_can_come_from_a_file(monkeypatch, setup_db, tmp_path):
    password = tmp_path / "auth-password"
    password.write_text("file-secret\n", encoding="utf-8")
    monkeypatch.setenv("CLEANPLEX_AUTH_USER", "admin")
    monkeypatch.delenv("CLEANPLEX_AUTH_PASSWORD", raising=False)
    monkeypatch.setenv("CLEANPLEX_AUTH_PASSWORD_FILE", str(password))
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        denied = await client.get("/api/settings")
        assert denied.status_code == 401
        ok = await client.get("/api/settings", headers=_basic("admin", "file-secret"))
        assert ok.status_code == 200


async def test_repeated_failed_logins_are_throttled(monkeypatch, setup_db):
    monkeypatch.setenv("CLEANPLEX_AUTH_USER", "admin")
    monkeypatch.setenv("CLEANPLEX_AUTH_PASSWORD", "s3cret")
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Requests without credentials prompt for a password; they never count.
        for _ in range(12):
            assert (await client.get("/api/settings")).status_code == 401
        # Ten failed Basic attempts fill the window; the next is throttled
        # even with the right password.
        for _ in range(10):
            assert (await client.get("/api/settings", headers=_basic("admin", "nope"))).status_code == 401
        throttled = await client.get("/api/settings", headers=_basic("admin", "s3cret"))
        assert throttled.status_code == 429
        assert throttled.headers["retry-after"] == "60"


def _clear_auth_env(monkeypatch):
    monkeypatch.delenv("CLEANPLEX_AUTH_USER", raising=False)
    monkeypatch.delenv("CLEANPLEX_AUTH_PASSWORD", raising=False)
    monkeypatch.delenv("CLEANPLEX_AUTH_PASSWORD_FILE", raising=False)
    monkeypatch.delenv("CLEANPLEX_REQUIRE_AUTH", raising=False)


async def test_no_auth_configured_logs_a_warning(monkeypatch, caplog):
    _clear_auth_env(monkeypatch)
    with caplog.at_level("WARNING", logger="cleanplex.web.app"):
        create_app()
    assert "UNAUTHENTICATED" in caplog.text


def test_require_auth_without_password_fails_startup(monkeypatch):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("CLEANPLEX_REQUIRE_AUTH", "1")
    with pytest.raises(RuntimeError, match="CLEANPLEX_REQUIRE_AUTH"):
        create_app()


async def test_require_auth_with_password_starts_and_enforces(monkeypatch, setup_db):
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv("CLEANPLEX_REQUIRE_AUTH", "1")
    monkeypatch.setenv("CLEANPLEX_AUTH_PASSWORD", "s3cret")
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/api/settings")).status_code == 401
        ok = await client.get("/api/settings", headers=_basic("admin", "s3cret"))
        assert ok.status_code == 200
