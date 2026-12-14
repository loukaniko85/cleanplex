# syntax=docker/dockerfile:1
# Cleanplex image (#194): app + ffmpeg + the nginx front door. See README "Docker".

FROM node:22-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# vite writes to ../cleanplex/web/static
RUN npm run build

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
# nginx.org stable, pinned, instead of Debian's older 1.22. The official
# package builds stream in statically; we verify that below.
ARG NGINX_VERSION=1.30.8-1~bookworm
# apt-get upgrade pulls Debian security fixes for the base packages (libc,
# util-linux, ...) that the pinned digest predates; the Trivy gate scans for
# exactly those, and weekly rebuilds keep them fresh. Done before the pinned
# nginx install below so the pin is never upgraded past.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
      curl gnupg ca-certificates \
    && curl -fsSL https://nginx.org/keys/nginx_signing.key \
       | gpg --dearmor -o /usr/share/keyrings/nginx-archive-keyring.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] https://nginx.org/packages/debian $(. /etc/os-release && echo $VERSION_CODENAME) nginx" \
       > /etc/apt/sources.list.d/nginx.list \
    && printf 'Package: *\nPin: origin nginx.org\nPin: release o=nginx\nPin-Priority: 900\n' \
       > /etc/apt/preferences.d/99nginx \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
       ffmpeg nginx=${NGINX_VERSION} nftables tini \
    && nginx -V 2>&1 | grep -q -- '--with-stream' \
    # curl/gnupg were only needed to fetch and verify the nginx repo key.
    && apt-get purge -y curl gnupg \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml LICENSE requirements.lock ./
# Runtime deps from the hashed lock (no dev/test extras). Regenerate with:
#   uv export --frozen --no-emit-project --format requirements-txt --hashes --output-file requirements.lock
# The base image's bundled pip (25.0.1) has fixed MEDIUM CVEs (CVE-2025-8869
# et al.); upgrade it so even all-severity scans stay clean. The ensurepip
# bundled wheels are then removed: SBOM scanners catalogue the setuptools
# 70.3.0 wheel there as an installed package (CVE-2025-47273 HIGH) even
# though it is never installed, and this app never creates venvs at runtime.
# Wheels' bundled SBOMs (dist-info/sboms/) go too: scanners read their
# components as installed packages, but they list build-time dependencies
# (filelock's SBOM carries setuptools 70.3.0), which are not in this image.
RUN pip install --no-cache-dir --upgrade "pip>=26.2.0" \
    && pip install --no-cache-dir --require-hashes -r requirements.lock \
    && rm -f /usr/local/lib/python3.12/ensurepip/_bundled/setuptools-*.whl \
             /usr/local/lib/python3.12/ensurepip/_bundled/pip-*.whl \
    && find /usr/local/lib/python3.12/site-packages -type d -name sboms -prune -exec rm -rf {} +
COPY cleanplex ./cleanplex
COPY --from=frontend /build/cleanplex/web/static ./cleanplex/web/static
RUN pip install --no-cache-dir --no-deps .
# pip/setuptools/wheel are build-only (the app never shells out to them);
# leaving an installer in an internet-facing image is needless attack surface.
RUN pip uninstall -y pip setuptools wheel
COPY docker/entrypoint.sh /entrypoint.sh

ENV CLEANPLEX_DATA=/data \
    CLEANPLEX_HOST=0.0.0.0 \
    CLEANPLEX_PROXY_HOST=127.0.0.1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
VOLUME /data
# 7979: web UI. 32480: the front door (publish it as Plex's public port, 32400).
EXPOSE 7979 32480
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD-SHELL python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7979/api/health', timeout=4)" || exit 1
ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
