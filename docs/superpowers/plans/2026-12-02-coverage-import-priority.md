# Coverage, Watched Import and Priority Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a coverage command center, a watched import folder, and priority-based scanning.

**Architecture:** DB helpers and additive migrations back two new domain modules (`coverage.py`, `import_watch.py`) and a priority score refresh; routes expose them; the frontend gets a Coverage page and small Settings controls. No upstream GitHub action.

**Spec:** `docs/superpowers/specs/2026-12-02-coverage-import-priority-design.md`

## Global Constraints

- All SQL in `database.py`; additive migrations only.
- No N+1 queries; coverage is one paginated query.
- Watched import reads only `import_watch_dir`, dedupes by path+size+mtime.
- Priority never overrides `force_scan`; manual priority always wins.
- Public/community mirrors remain read-only; no new writes upstream.

## Task 1: Priority fields and queue order

- Add `last_viewed_at INTEGER DEFAULT 0`, `priority INTEGER DEFAULT 0` to `scan_jobs`; indexes on priority.
- Add `MediaItem.last_viewed_at` and populate from Plex `lastViewedAt`; persist in `upsert_scan_jobs_batch`.
- Change `_QUEUE_ORDER` to `force_scan DESC, priority DESC, queue_pos, id`.
- Add `db.refresh_priority_scores(now)` and `db.set_manual_priority(guids)`.
- Tests: queue order prefers priority; scores for playing/watched/recent.

## Task 2: Coverage query and resolve route

- `db.get_coverage_titles(limit, offset, library_id, state, query)` and `db.get_coverage_counts()`.
- `cleanplex/coverage.py`: `resolve_titles(guids, sources)` with bounded batch and per-title outcomes; VideoSkip enqueue, SkipDB apply, WhenJumpScare, force scan.
- `GET /api/coverage/titles`, `GET /api/coverage/counts`, `POST /api/coverage/resolve`.
- Tests: states, pagination, resolve order, 422 over 50 titles.

## Task 3: Watched import folder

- Table `import_watch_seen(path PK, size, mtime, status, error, imported, updated_at)`.
- `cleanplex/import_watch.py`: `scan_once()` with filename/sidecar match, existing importer dispatch, move to `done/`, error recording.
- `import_watch_supervisor(stop)` every 60 s inside the scan window; container starts it.
- `GET /api/import/watch/status`, `POST /api/import/watch/scan`.
- Tests: filename match, dedupe, ambiguous skip, successful move.

## Task 4: Coverage UI and verification

- `frontend/src/pages/Coverage.tsx`: summary cards, filters, bounded Resolve batch, watch status.
- Add sidebar route `/coverage`.
- Settings: watch directory field and “Prioritise watched” button.
- Run full `pytest`, `npm test`, `npm run build`; commit and push fork `main`.
