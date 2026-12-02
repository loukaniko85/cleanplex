# Coverage, watched import and priority scanning design

## Intent

Make a large library usable: show which titles have coverage and from where,
import skip files from a watched folder, and scan the titles the household
actually watches first. No upstream GitHub issue or PR is part of this work.

## Goals

1. **Coverage command center** — one page per title showing local scan status,
   VideoSkip, SkipDB, WhenJumpScare and community claims, with a batch
   “Resolve missing” action that runs the right source.
2. **Watched import folder** — a mounted directory of `.skp`, `.edl`, `.mcf`
   and `.txt` files is matched to library titles and imported automatically.
3. **Priority scanner** — order the scan queue by what is currently playing,
   recently watched, recently added, then the rest; manual priority always wins.

## Non-goals

- No new catalogue mirrors.
- No change to the filter threshold or the front door.
- No automatic writes to Plex or community services.

## 1. Coverage command center

**Data:** one SQL query joins `scan_jobs` / `title_versions` with aggregated
segment sources (`segments.source`, `sources`), `videoskip_queue.status`,
`skipdb_segment`, `hayaa_claims` and `plex_markers`. Return one row per title:
`plex_guid, title, year, media_type, library_id, local_segments,
videoskip_status, skipdb_matches, jumpscare_available, community_claims,
last_scanned, coverage_state`.

`coverage_state` is one of `local`, `imported`, `community`, `available`,
`missing`. The query is paginated (`limit`/`offset`) and filterable by library,
state and search; no N+1 calls.

**API:** `GET /api/coverage/titles` (paginated) and
`POST /api/coverage/resolve` with `{plex_guids: [...], sources: [...]}`. Resolve
runs in this order: VideoSkip queue → SkipDB apply → WhenJumpScare (films) →
community pull for that title → force local scan. It returns per-title outcomes.

**UI:** a `Coverage` page (sidebar) with summary cards, a state filter, rows
using the existing Browse row primitives, and a bounded batch action (max 50
titles) with an `AbortController` and progress text.

**DB:** add `db.get_coverage_titles(...)` and `db.get_coverage_counts()`;
indexes already exist on `segments.plex_guid`, `scan_jobs.library_id` and
`title_versions.status`.

## 2. Watched import folder

**Setting:** `import_watch_dir` (host path mounted into the container), disabled
when empty. Only files inside that directory are read.

**Matcher:** filename stem is normalised and parsed as `Title (Year)` or
`Title`; match order is exact normalised title + year, exact title, then IMDb id
in a sidecar `.json` (`{"imdb_id": "tt..."}`). Ambiguous matches are skipped and
reported, never guessed.

**Job:** `import_watch_supervisor` checks every 60 s, processes at most 20 files
per tick, imports through the existing `importers` + `insert_segments_bulk`, and
records each file in `import_watch_seen` (path, size, mtime, status, error) so a
restart never re-imports. Successful files move to `<dir>/done/`; failures stay
in place with the error shown in the UI. It runs in the scan window by default.

**API/UI:** `GET /api/import/watch/status` and `POST /api/import/watch/scan`;
Settings shows the directory, counts and last error.

## 3. Priority scanner

**Signals:** add `last_viewed_at` (Plex `lastViewedAt`, unix seconds) and
`priority` (integer, default 0) to `scan_jobs` via additive migrations. Priority
is computed as:
- currently playing: +1000
- watched in the last 30 days: +500
- watched ever: +200
- added in the last 30 days: +100
- manual priority: +10000

**Queue:** `_QUEUE_ORDER` becomes
`COALESCE(v.force_scan,0) DESC, COALESCE(j.priority,0) DESC, v.queue_pos, v.id`.
`db.refresh_priority_scores()` recomputes priorities after a library sync and
when a session starts; `POST /api/scanner/priority` accepts a list of GUIDs for
manual priority.

**UI:** “Scan next” toggle on title rows and a “Prioritise watched” button in
Settings → Scan Scope. The queue view shows the first ten titles in order.

## Verification

- Unit tests: coverage query states, importer filename matching and dedupe,
  priority score ordering.
- Integration tests: coverage list/resolve routes, watched-folder status.
- Full `pytest`, `npm test`, `npm run build`.
- Container smoke: mount a watch folder with one `.skp`, confirm it imports
  once and appears in coverage; confirm a currently-playing title moves to the
  front of the queue.
