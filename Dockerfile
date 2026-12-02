# syntax=docker/dockerfile:1
# Cleanplex image (#194): app + ffmpeg + the nginx front door. See README "Docker".

FROM node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS frontend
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
RUN apt-get update && apt-get install -y --no-install-recommends \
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
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml LICENSE ./
# Dependencies in their own layer: rebuilding after a code change does not reinstall them.
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/deps.txt \
    && pip install --no-cache-dir -r /tmp/deps.txt
COPY cleanplex ./cleanplex
COPY --from=frontend /build/cleanplex/web/static ./cleanplex/web/static
RUN pip install --no-cache-dir --no-deps .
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
  CMD curl -fsS http://127.0.0.1:7979/api/health >/dev/null || exit 1
ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
