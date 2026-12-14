# Audit Remediation Implementation Plan

**Goal:** Fix every confirmed finding from the 2026-12-14 project audit that is safe to fix in one change on branch `fix/audit-remediation`.

**Decisions (user-confirmed):**
- Brand: **Cleanplex everywhere** (website/docs/installers/bundles). Internal HayAA sync service/table identifiers in `cleanplex/` are untouched — they name an external service, not the product brand.
- Auth: loud startup warning when no auth password is configured + opt-in `CLEANPLEX_REQUIRE_AUTH=1` fails startup without one. No breaking default change.
- `database.py` split (6,178 lines / 266 functions): **deferred** to its own PR; module boundary map recorded below.

## Tasks

- [x] Restore exec bits on shell scripts (`docker/entrypoint.sh`, `scripts/*.sh`, `website/install.sh`).
- [x] CI: SHA-pin all actions; `persist-credentials: false` on checkout; top-level `permissions` in `docker.yml`; Trivy `exit-code: "1"`; new `test.yml` (pytest via `uv sync --frozen --extra test`, ffmpeg, frontend build for static tests + static-drift check, vitest).
- [x] Lockfile: generate hashed `requirements.lock` (`uv export --frozen --no-emit-project --hashes`); Dockerfiles + service installers install with `--require-hashes`; delete hand-duplicated `requirements.txt`.
- [x] Installers: Cleanplex bundle URLs (`loukaniko85/Cleanplex`, version-less `cleanplex.tar.gz`/`.zip` assets + `.sha256` published by release workflow and verified by installers); `CLEANPLEX_*` env names primary, `HAYAA_*` fallback; pinned uv bootstrap instead of `curl | sh`; drop `sudo -E` in `deploy.sh`.
- [x] Release workflow: publish version-less assets + SHA-256 sums alongside versioned bundles.
- [x] Images: digest-pin `plex` in compose; `cleanplex.service` non-root user.
- [x] Backend: auth warning/`REQUIRE_AUTH`; `bg_jobs` bare except → logged; settings error echo → generic message; direct player commands validate client address (private/loopback/link-local/single-label or `.local` names) and try header-token variants before URL-token; `/plex-image` restricted to image path prefixes, no `..`.
- [x] Frontend: `text-faint`→`text-muted` for text; move hardcoded strings in VideoSkip/Coverage/System to `i18n/en.ts`; enable `noUnusedLocals/Parameters`; reset `FakeEventSource.instances` between tests; vitest coverage thresholds; smoke tests for VideoSkip/Coverage pages; deterministic BulkRescan test.
- [x] Tests: replace wall-clock sleeps in scanner inference-pool tests with event-gated synchronization.
- [x] Branding sweep: `website/**/*.md`, `mkdocs.yml` site/repo/copyright → Cleanplex + `loukaniko85` fork (internal `hayaa` sync identifiers excluded); remove empty untracked `e2e/`.
- [x] Verify: full pytest (minus ML-wheel-only `test_siglip_detector.py` on this musl host), frontend vitest + build, `bash -n` on scripts, YAML parse of workflows.

## Deferred: `database.py` split (separate PR)

Split by domain with `cleanplex/database.py` re-exporting the public surface so callers (`from . import database as db`) don't change:

| Proposed module | Contents (current function groups) |
|---|---|
| `db/connection.py` | `set_db_path`, `get_db_path`, `get_connection`, pragmas, `_in`, schema DDL in `init_db` |
| `db/settings.py` | `get_all_settings`, `get/set_setting`, `update_settings`, JSON-list helpers |
| `db/segments.py` | segment getters/upserts/merges, `removed_segments`, false positives, relabel |
| `db/queue.py` | scan jobs, queue ordering, `title_versions` lifecycle, purge |
| `db/skip_events.py` | skip recording/counts/analytics, `_skip_event_range` |
| `db/users.py` | user category prefs, filters, profiles |
| `db/sync.py` | HayAA sync state/titles/claims/sent/overrides (internal service names kept) |
| `db/jobs.py` | background jobs, markers, keyframe index, cache/meta |

Prerequisite: full suite green in CI (new `test.yml`) before moving code; move one module per commit with re-exports retained.

## Review focus

- Existing no-auth installs must still start (warning only) unless `CLEANPLEX_REQUIRE_AUTH=1`.
- Direct player commands to legit LAN clients (incl. `.local` hostnames) must keep working.
- `/plex-image` must keep serving `/library/metadata/*/thumb/*`, `/photo/:/transcode`, `/:/transcode` paths used by UI.
- Installer checksum verification must not break local-path bundle installs.
- Hashed lockfile must install on glibc Docker images (primary) — musl local env excludes ML wheels only.
