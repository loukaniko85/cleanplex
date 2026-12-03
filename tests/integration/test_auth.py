"""Optional HTTP Basic authentication for the admin UI and API."""

from __future__ import annotations

import base64

import httpx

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
