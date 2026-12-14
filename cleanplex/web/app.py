"""FastAPI application factory."""

from __future__ import annotations

import base64
import hmac
import os
import time
import traceback
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..logger import get_logger
from .routes.settings import router as settings_router
from .routes.sessions import router as sessions_router
from .routes.users import router as users_router
from .routes.segments import router as segments_router
from .routes.scanner_routes import router as scanner_router
from .routes.thumbnails import router as thumbnails_router
from .routes.mcp_routes import router as mcp_router
from .routes.analytics_routes import router as analytics_router
from .routes.marker_routes import router as marker_router
from .routes.import_routes import router as import_router
from .routes.events_routes import router as events_router
from .routes.enforcement_routes import router as enforcement_router
from .routes.setup_routes import router as setup_router
from .routes.videoskip_routes import router as videoskip_router
from .routes.jumpscare_routes import router as jumpscare_router
from .routes.coverage_routes import router as coverage_router
from .routes.import_watch_routes import router as import_watch_router
from .routes.system_routes import router as system_router

STATIC_DIR = Path(__file__).parent / "static"

# index.html names the current bundle, so the browser must revalidate it on every
# load (a cheap 304 via ETag); without this Safari kept serving the pre-deploy
# shell and its old JavaScript (#94).
_SHELL_CACHE = "no-cache"
# Vite puts a content hash in every asset file name, so a cached copy is never stale.
_ASSET_CACHE = "public, max-age=31536000, immutable"


class _HashedAssets(StaticFiles):
    """Static files whose names change whenever their content does."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = _ASSET_CACHE
        return response
logger = get_logger(__name__)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Cleanplex",
        description="Plex content filter service",
        version=__version__,
    )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled error %s %s — %s\n%s",
            request.method,
            request.url.path,
            exc,
            traceback.format_exc(),
        )
        # Never return internal details to a remote client; the log has the traceback.
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        # The SPA has no external scripts, fonts or frames; inline styles are used
        # by React and by the existing `style` props, so style-src allows them.
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        return response

    auth_user = os.environ.get("CLEANPLEX_AUTH_USER", "").strip()
    auth_password = os.environ.get("CLEANPLEX_AUTH_PASSWORD", "")
    if not auth_password:
        password_file = os.environ.get("CLEANPLEX_AUTH_PASSWORD_FILE", "").strip()
        if password_file:
            try:
                auth_password = Path(password_file).read_text(encoding="utf-8").strip()
            except OSError as exc:
                logger.warning("Could not read CLEANPLEX_AUTH_PASSWORD_FILE: %s", exc)
    require_auth = os.environ.get("CLEANPLEX_REQUIRE_AUTH", "").strip().lower() in {"1", "true", "yes", "on"}
    if require_auth and not auth_password:
        raise RuntimeError(
            "CLEANPLEX_REQUIRE_AUTH=1 but no CLEANPLEX_AUTH_PASSWORD or "
            "CLEANPLEX_AUTH_PASSWORD_FILE is configured; refusing to start unauthenticated"
        )
    if not auth_password:
        logger.warning(
            "No CLEANPLEX_AUTH_PASSWORD configured — the web UI and API are UNAUTHENTICATED. "
            "Set CLEANPLEX_AUTH_PASSWORD before exposing this beyond loopback or a trusted LAN, "
            "or set CLEANPLEX_REQUIRE_AUTH=1 to require one."
        )
    if auth_password:
        expected_user = auth_user or "admin"

        def _unauthorized() -> JSONResponse:
            return JSONResponse(
                status_code=401,
                content={"detail": "Authentication required"},
                headers={"WWW-Authenticate": 'Basic realm="Cleanplex", charset="UTF-8"'},
            )

        # Throttle online password guessing when the UI is internet-facing:
        # repeated failed Basic attempts from one client IP get 429s for a
        # minute. Only attempts presenting credentials count, so a browser's
        # initial unauthenticated request (which prompts for a password)
        # never does.
        _FAIL_WINDOW_S = 60.0
        _FAIL_LIMIT = 10
        _failures: dict[str, list[float]] = {}

        def _recent_failures(client_ip: str, now: float) -> list[float]:
            recent = [t for t in _failures.get(client_ip, []) if now - t < _FAIL_WINDOW_S]
            if recent:
                _failures[client_ip] = recent
            else:
                _failures.pop(client_ip, None)
            return recent

        def _record_failure(client_ip: str, now: float) -> None:
            recent = _recent_failures(client_ip, now)
            recent.append(now)
            _failures[client_ip] = recent
            if len(_failures) > 4096:  # bound memory under an IP-spraying scanner
                for stale in [k for k in list(_failures) if not _recent_failures(k, now)]:
                    del _failures[stale]

        @app.middleware("http")
        async def _basic_auth(request: Request, call_next):
            if request.url.path == "/api/health":
                return await call_next(request)
            header = request.headers.get("authorization", "")
            if header.lower().startswith("basic "):
                client_ip = request.client.host if request.client else ""
                now = time.monotonic()
                if len(_recent_failures(client_ip, now)) >= _FAIL_LIMIT:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Too many authentication attempts"},
                        headers={"Retry-After": str(int(_FAIL_WINDOW_S))},
                    )
                try:
                    raw = base64.b64decode(header.split(" ", 1)[1], validate=True).decode("utf-8")
                    user, password = raw.split(":", 1)
                except (ValueError, UnicodeDecodeError):
                    _record_failure(client_ip, now)
                    return _unauthorized()
                if hmac.compare_digest(user, expected_user) and hmac.compare_digest(password, auth_password):
                    _failures.pop(client_ip, None)
                    return await call_next(request)
                _record_failure(client_ip, now)
            return _unauthorized()

    # The SPA is served from this origin and the Vite dev server proxies /api, so no
    # cross-origin caller is needed; extra origins are opt-in (#155).
    cors_origins = [o.strip() for o in os.environ.get("CLEANPLEX_CORS_ORIGINS", "").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", include_in_schema=False)
    async def health():
        """Unauthenticated liveness probe for the container healthcheck."""
        return {"ok": True}

    app.include_router(settings_router)
    app.include_router(sessions_router)
    app.include_router(users_router)
    app.include_router(segments_router)
    app.include_router(scanner_router)
    app.include_router(thumbnails_router)
    app.include_router(mcp_router)
    app.include_router(analytics_router)
    app.include_router(marker_router)
    app.include_router(import_router)
    app.include_router(events_router)
    app.include_router(enforcement_router)
    app.include_router(setup_router)
    app.include_router(videoskip_router)
    app.include_router(jumpscare_router)
    app.include_router(coverage_router)
    app.include_router(import_watch_router)
    app.include_router(system_router)

    # Serve built React frontend (if present)
    if STATIC_DIR.exists():
        app.mount("/assets", _HashedAssets(directory=str(STATIC_DIR / "assets")), name="assets")

        @app.get("/", include_in_schema=False)
        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str = ""):
            index = STATIC_DIR / "index.html"
            if index.exists():
                return FileResponse(str(index), headers={"Cache-Control": _SHELL_CACHE})
            return {"message": "Cleanplex API running. Frontend not built yet."}

    return app
