# Additional catalogue sources design

## Intent

Make Cleanplex useful on a large library by adding three local data sources:
a full SkipDB mirror, an on-demand WhenJumpScare cache, and a shorter Hayaa
claim-refresh interval. Everything stays in our fork; no upstream GitHub
issue, PR or comment is created.

## Goals

- Mirror SkipDB's public daily dump into `/data`, with delta updates by
  `updated_at`, and use its intro/recap/outro/preview timings as skip segments.
- Cache only the WhenJumpScare titles Cleanplex actually looks up, with a TTL,
  so repeat lookups are instant and those titles work offline; do not copy the
  full dataset.
- Refresh Hayaa claims every 6 hours by default instead of 12, still respecting
  quotas, pause state and Retry-After.
- Show all three as status panels in the UI.

## Non-goals / anti-goals

- No bulk copy of WhenJumpScare's ~1,200-film list; its legal notice forbids
  republishing the database or bulk datasets.
- No change to Hayaa's apply matrix, consensus rules or quotas.
- No new third-party source beyond SkipDB and the WhenJumpScare cache in this
  design.
- No upstream GitHub action of any kind.

## Constraints

- All SQL lives in `database.py`; migrations are additive only.
- SkipDB download comes from the published GitHub Release dump (~4 MB), not
  from their rate-limited API.
- WhenJumpScare requests continue through the existing rate-limited client.
- Imported segments keep their source prefixes (`skipdb:`, `whenjumpscare:`)
  and remain excluded from Hayaa sync.
- Mirror/cache failures never break startup.

## Approach

1. **SkipDB** — new `cleanplex/skipdb_catalog.py`:
   - `DUMP_URL` points at `skipdb-dump.json` from the `data-latest` release.
   - `parse_dump(payload)` returns only `status == "approved"` segments with
     positive score, converting `segment_type` to the Cleanplex `commercials`
     category, `action="skip"`, `severity="minimal"`, `source="skipdb:<id>"`.
   - `refresh()` downloads the dump, stores rows whose `updated_at` is newer
     than the stored checkpoint, and records `last_sync`, counts and errors in
     `skipdb_state`.
   - New tables: `skipdb_segment` (id PK, imdb_id, title, media_type, season,
     episode, segment_type, start_ms, end_ms, status, score, updated_at) and
     `skipdb_state` (key/value).
   - Matching uses IMDb ID first, then normalised title/season/episode;
     converted segments are inserted through the existing importer validation.
   - A `skipdb_supervisor` in `container.py` refreshes once at start, then on
     `videoskip_skipdb_refresh_hours` (default 24).

2. **WhenJumpScare** — new `cleanplex/whenjumpscare_cache.py`:
   - Table `whenjumpscare_cache` (tmdb_id PK, title, scares_json, fetched_at).
   - `async get_scares(tmdb_id, client)` returns cached rows younger than
     `whenjumpscare_cache_ttl_days` (default 7); otherwise calls the existing
     `WhenJumpScareClient` for one movie page, parses it with
     `whenjumpscare.parse_movie_page`, stores the result and returns it.
   - Only titles requested by the user/library are ever stored; no walk of
     `/all-jumpscares`.
   - `whenjumpscare_service` uses the cache instead of calling the site for
     every repeat lookup.

3. **Hayaa** — change the default `hayaa_sync_interval_h` from 12 to 6 in
   `database.py` defaults and in `hayaa_sync/status.py`; keep the existing
   300-second check loop, quota handling and opt-in switch.

4. **UI/API** — add `GET /api/skipdb/status`, `POST /api/skipdb/refresh`,
   `GET /api/whenjumpscare/cache/status` and a Refresh control for the cache.
   The VideoSkip/Sources page shows counts, last refresh and errors for all
   three sources.

5. **Docs** — update `CLAUDE.md` §5.4 locally to permit the SkipDB mirror and
   the bounded WhenJumpScare cache, restating the Hayaa exclusion. Update
   README with the new settings.

## Verification

- Unit tests: dump parser, delta upsert, IMDb matching, cache TTL expiry,
  Hayaa interval default.
- Integration tests: new status/refresh routes.
- Full `pytest`, `npm test`, `npm run build`.
- Container smoke: restart, confirm SkipDB status has a non-zero count and
  WhenJumpScare cache is populated only after a lookup.
