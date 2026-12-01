# VideoSkip catalogue mirror design

## Intent

The user wants the VideoSkip Exchange catalogue mirrored locally inside the
Cleanplex container, refreshed on a configurable interval, so a large Plex
library can be matched without repeated live lookups. This deliberately
changes the existing rule in `CLAUDE.md` §5.4 that forbids mirroring a third-party
catalogue. The change is fork-local only — no upstream issue or PR will be
filed.

## Goals

- Mirror the catalogue index, video metadata, skip-file metadata and `.skp`
  bodies into the Cleanplex database under `/data`.
- Match library titles against the local mirror, falling back to the live
  Exchange only when the mirror has no candidate.
- Refresh on a configurable interval (`videoskip_catalog_refresh_hours`,
  default 24) from inside the container, without blocking the app or front door.
- Apply only changed rows/changed files on each refresh (delta upsert), and
  never fail startup because the Exchange is down.

## Non-goals / anti-goals

- No upstream GitHub issue, PR or request of any kind.
- No change to the Hayaa-sync exclusion: VideoSkip-imported segments are still
  never sent as this instance's own detections (§5.7 stays true in behaviour).
- No change to the Exchange itself; no scraping faster than the existing
  one-request-per-second client.

## Constraints

- All SQL lives in `database.py`; new tables are additive migrations.
- Every request goes through `videoskip.VideoSkipClient`, which already
  serialises and rate-limits requests and retries with a ceiling.
- The mirror is bounded: only catalogue pages A-Z + `misc`, only video pages
  listed there, and only `.skp` files referenced by those pages.
- Mirror state lives in `/data`, so it survives container restarts and is
  covered by the existing backup job.

## Approach

1. `cleanplex/videoskip_catalog.py` owns the mirror:
   - `parse_browse_page(page)` returns video IDs from `/exchange/browsevideos/<letter>/`.
   - `refresh(db, client)` walks A-Z + `misc`, then each video page, then each
     referenced `.skp`; it upserts `videoskip_catalog_video` /
     `videoskip_catalog_skip` rows only when content changed.
   - `find_candidates(...)` and `get_skip_body(skip_id)` read the local mirror.
   - `catalog_supervisor(stop)` runs an initial refresh, then sleeps for the
     configured interval, logging failures and continuing.
2. `database.py` gains three additive tables: `videoskip_catalog_video`,
   `videoskip_catalog_skip`, `videoskip_catalog_state`, plus batch upsert,
   candidate lookup, skip-body lookup and status helpers.
3. `videoskip_service.fetch_best` tries the local mirror first; if it returns
   no candidate, it calls the existing live `find_candidates`. Import uses the
   cached `.skp` body when available.
4. `container.py` starts `catalog_supervisor` beside the front-door supervisor
   and cancels it on shutdown.
5. `videoskip_routes.py` exposes `GET /api/videoskip/mirror` (status: last
   refresh, video/skip counts, errors) and `POST /api/videoskip/mirror/refresh`
   (manual refresh). The VideoSkip page shows the status and the refresh
   interval is a Settings value.
6. `CLAUDE.md` §5.4 is updated locally to permit this bounded mirror and to
   state that mirror-derived segments still do not reach Hayaa sync.

## Delta semantics

There is no ETag/Last-Modified header on Exchange pages, so a refresh re-reads
the index pages and known video pages at the existing one-request-per-second
pace. New video IDs and new/changed skip IDs are fetched; unchanged rows keep
their stored body and `updated_at`. A refresh never deletes rows for videos
that temporarily disappear from the index.

## Verification

- Unit tests: browse-page parser, delta upsert (no write for unchanged content),
  local candidate scoring, live fallback.
- Integration tests: mirror status and manual-refresh endpoints.
- Full `pytest` and `npm test` / `npm run build`.
- Container smoke: restart the image, confirm `videoskip_catalog_state.last_refresh`
  advances and the VideoSkip page shows a populated mirror.
