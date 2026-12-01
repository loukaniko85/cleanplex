# VideoSkip Catalogue Mirror Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mirror the VideoSkip Exchange catalogue into `/data`, refresh it on a configurable timer inside the container, and match library titles from the local copy with a live fallback.

**Architecture:** A new `videoskip_catalog.py` module uses the existing rate-limited `VideoSkipClient` to walk the alphabetical index, video pages and `.skp` files; `database.py` owns additive tables and all SQL; `videoskip_service.fetch_best` prefers the local mirror; `container.py` supervises the periodic refresh beside the front door. No upstream GitHub action is part of this work.

**Tech Stack:** Python 3.11+, aiosqlite, httpx (existing client), pytest-asyncio, FastAPI, React/TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-01-videoskip-catalog-mirror-design.md`

## Global Constraints

- Do not create, edit, close or comment on anything in `nazmolla/Cleanplex` on GitHub.
- All SQL lives in `cleanplex/database.py`; migrations are additive only.
- Every Exchange request goes through `videoskip.VideoSkipClient` (one request/second, bounded retries).
- Mirror discovery is bounded to `/exchange/browsevideos/A/` … `Z` plus `misc`, and to video/skip IDs found there.
- An unreachable Exchange must never fail container startup or the app.
- Mirror-derived segments remain excluded from Hayaa sync (source prefix `videoskip:`).
- Mirror state lives under `CLEANPLEX_DATA` (`/data` in the container).

## Review Focus

- Exchange offline during startup — refresh records an error status and the supervisor keeps running; pinned in Task 3's `test_refresh_failure_records_status_and_does_not_raise`.
- Unchanged `.skp` file must not be rewritten on delta refresh — pinned in Task 1's `test_upsert_skip_keeps_unchanged_body_and_timestamp`.
- Video temporarily missing from the index must not be deleted — pinned in Task 1's `test_refresh_does_not_delete_missing_videos` (Task 2 exercises the refresh path).
- Wrong-title/IMDb candidate must be rejected by the local matcher — pinned in Task 2's `test_local_candidates_reject_wrong_imdb`.
- Mirrored segments must not be pushed to Hayaa — pinned in Task 4's `test_videoskip_source_still_excluded_from_hayaa`.

---

### Task 1: Database tables and helpers

**Files:**
- Modify: `cleanplex/database.py` (schema near line 250, helpers near line 5089)
- Test: `tests/unit/test_database.py`

**Interfaces:**
- Consumes: existing `get_setting`, `set_setting`, in-memory SQLite fixture.
- Produces:
  - `upsert_catalog_video(video_id: str, fields: dict) -> bool`
  - `upsert_catalog_skip(skip_id: str, video_id: str, fields: dict, body: str) -> bool`
  - `get_catalog_video(video_id: str) -> dict | None`
  - `get_catalog_skip_body(skip_id: str) -> str | None`
  - `count_catalog_rows() -> dict`
  - `set_catalog_state(key: str, value: str) -> None`, `get_catalog_state(key: str, default: str = "") -> str`
  - `iter_catalog_videos() -> list[dict]`

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_database.py`:

```python
async def test_upsert_skip_keeps_unchanged_body_and_timestamp(db):
    await db.upsert_catalog_skip("12", "442", {"filters": "Adults"}, "cut 1-2")
    original = await db.get_catalog_skip_body("12")
    changed = await db.upsert_catalog_skip("12", "442", {"filters": "Adults"}, "cut 1-2")
    assert changed is False
    assert await db.get_catalog_skip_body("12") == original

async def test_get_catalog_skip_body_returns_none_for_unknown_id(db):
    assert await db.get_catalog_skip_body("999") is None

async def test_count_catalog_rows_starts_at_zero(db):
    assert await db.count_catalog_rows() == {"videos": 0, "skips": 0}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/unit/test_database.py -k catalog -v`
Expected: FAIL with `AttributeError` / missing table.

- [ ] **Step 3: Add the additive schema and helpers**

Add tables in the `SCHEMA` string: `videoskip_catalog_video` (`video_id` PK, title, year, series, season, episode, imdb_id, content_rating, fingerprint TEXT, updated_at), `videoskip_catalog_skip` (`skip_id` PK, video_id, author, uploaded, filters, downloads, body, fingerprint, updated_at), `videoskip_catalog_state` (`key` PK, value). Index `video_id`, `imdb_id`, and `series/season/episode`. Implement helpers with `INSERT ... ON CONFLICT` only when the computed fingerprint differs; `count_catalog_rows` uses two `SELECT COUNT(*)` calls (no `len()` of full rows).

- [ ] **Step 4: Run the tests and verify they pass**

Run: `pytest tests/unit/test_database.py -k catalog -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add cleanplex/database.py tests/unit/test_database.py
git commit -m "feat: add VideoSkip catalogue mirror tables

Part of the local catalogue mirror work"
```

### Task 2: Catalogue client and local matching

**Files:**
- Create: `cleanplex/videoskip_catalog.py`
- Test: `tests/unit/test_videoskip_catalog.py`

**Interfaces:**
- Consumes: `videoskip.VideoSkipClient`, `videoskip.parse_video_page`, `videoskip.VideoRef`, `videoskip.score_match`, `database` helpers from Task 1.
- Produces:
  - `parse_browse_page(page: str) -> list[str]`
  - `async refresh(client: VideoSkipClient, db_module=database) -> dict`
  - `async find_candidates(**match_args) -> list[VideoRef]`
  - `async get_skip_body(skip_id: str) -> str | None`

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_videoskip_catalog.py`:

```python
def test_parse_browse_page_extracts_video_ids():
    page = '<a href="/exchange/videos/442/">Movie (2011)</a><a href="/exchange/videos/8384/">Other</a>'
    assert parse_browse_page(page) == ["442", "8384"]

def test_local_candidates_reject_wrong_imdb():
    stored = make_video(imdb_id="tt123", title="Same")
    assert find_candidates_sync(stored, media_type="movie", title="Same", imdb_id="tt999") == []
```

Use `httpx.MockTransport` for a `refresh` test that serves 27 index pages with one video each and asserts `videos=27`, plus a refresh-failure test that returns HTTP 500 and asserts the result contains `"error"` rather than raising.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/unit/test_videoskip_catalog.py -v`
Expected: FAIL on missing module.

- [ ] **Step 3: Implement the catalog module**

Implement `parse_browse_page` with a small regex reusing `videoskip._VIDEO_LINK_RE`. `refresh` walks `A`-`Z` + `misc`, calls `client.get_video` for each discovered ID, then `client.download_skip` for each skip ID; it fingerprints title/skip fields and body with SHA-256 and calls the Task 1 upserts only on change. Errors are collected into the returned status dict; no exceptions escape. `find_candidates` reconstructs `VideoRef` rows from `iter_catalog_videos()` and applies `videoskip.score_match` with the same arguments as `find_candidates`; it returns the top four with skip files.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/unit/test_videoskip_catalog.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add cleanplex/videoskip_catalog.py tests/unit/test_videoskip_catalog.py
git commit -m "feat: mirror the VideoSkip catalogue locally

Part of the local catalogue mirror work"
```

### Task 3: Local-first lookup and container supervisor

**Files:**
- Modify: `cleanplex/videoskip_service.py`, `cleanplex/container.py`
- Test: `tests/unit/test_videoskip_service.py`, `tests/unit/test_container_mirror.py`

**Interfaces:**
- Consumes: `videoskip_catalog.find_candidates`/`get_skip_body`, `videoskip.get_client().find_candidates`, `container.frontdoor_supervisor` pattern.
- Produces: `catalog_supervisor(stop: asyncio.Event) -> None`; `fetch_best` prefers local candidates.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_videoskip_service.py`:

```python
async def test_fetch_best_uses_local_catalog_before_live_search(monkeypatch):
    calls = []
    monkeypatch.setattr(videoskip_catalog, "find_candidates", lambda **kw: calls.append("local") or [video])
    monkeypatch.setattr(videoskip_client, "find_candidates", lambda **kw: (_ for _ in ()).throw(AssertionError("live search called")))
    result = await videoskip_service.fetch_best(job)
    assert calls == ["local"]
```

In `tests/unit/test_container_mirror.py`:

```python
async def test_refresh_failure_records_status_and_does_not_raise(monkeypatch):
    monkeypatch.setattr(videoskip_catalog, "refresh", failing_refresh)
    await videoskip_catalog.catalog_supervisor(asyncio.Event())  # with a stop event set before the first wait
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/unit/test_videoskip_service.py tests/unit/test_container_mirror.py -v`
Expected: FAIL on missing `catalog_supervisor` / local-first call.

- [ ] **Step 3: Wire the service and the supervisor**

In `fetch_best`, call `videoskip_catalog.find_candidates(**args, limit=1)` first; only if it returns empty call the live `videoskip.get_client().find_candidates`. In import, prefer `videoskip_catalog.get_skip_body(skip_id)` over `download_skip`. Add `catalog_supervisor` in `container.py`: if `CLEANPLEX_CATALOG_MIRROR` is `0`, log and return; otherwise refresh once, then loop sleeping for `videoskip_catalog_refresh_hours` (default 24) or `CLEANPLEX_CATALOG_REFRESH_HOURS`, stopping on the event. Start it in `_amain` beside `door` and await it at shutdown.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest tests/unit/test_videoskip_service.py tests/unit/test_container_mirror.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add cleanplex/videoskip_service.py cleanplex/container.py tests/unit/test_videoskip_service.py tests/unit/test_container_mirror.py
git commit -m "feat: use the local catalogue mirror in lookup and container

Part of the local catalogue mirror work"
```

### Task 4: API, UI, docs and verification

**Files:**
- Modify: `cleanplex/web/routes/videoskip_routes.py`, `frontend/src/pages/VideoSkip.tsx`, `README.md`, `CLAUDE.md`
- Test: `tests/integration/test_routes_videoskip_mirror.py`

**Interfaces:**
- Consumes: `videoskip_catalog.refresh`, `database.count_catalog_rows`/`get_catalog_state`.
- Produces: `GET /api/videoskip/mirror`, `POST /api/videoskip/mirror/refresh`.

- [ ] **Step 1: Write the failing route tests**

```python
async def test_mirror_status_returns_counts_and_last_refresh(client):
    r = await client.get("/api/videoskip/mirror")
    assert r.status_code == 200
    assert set(("videos", "skips", "last_refresh", "error")) <= set(r.json())

async def test_manual_refresh_returns_updated_status(client):
    r = await client.post("/api/videoskip/mirror/refresh")
    assert r.status_code == 200
    assert "videos" in r.json()

def test_videoskip_source_still_excluded_from_hayaa():
    from cleanplex.hayaa_sync.models import FAMILY_OF_SOURCE
    assert "videoskip" not in FAMILY_OF_SOURCE
    assert not any(key.startswith("videoskip") for key in FAMILY_OF_SOURCE)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/integration/test_routes_videoskip_mirror.py -v`
Expected: FAIL on 404.

- [ ] **Step 3: Implement routes, UI and docs**

Add the two routes with short docstrings. In `VideoSkip.tsx`, show a small “Local catalogue: N videos, M skip files, refreshed at …” panel with a Refresh button. Add `CLEANPLEX_CATALOG_MIRROR` and `CLEANPLEX_CATALOG_REFRESH_HOURS` to the README configuration table. Update `CLAUDE.md` §5.4 locally to permit the bounded mirror and restate the Hayaa exclusion in §5.7; do not contact upstream.

- [ ] **Step 4: Run full verification**

Run: `pytest tests/ -q --ignore=tests/unit/test_siglip_detector.py`, then `cd frontend && npm test && npm run build`. Expected: backend has only the 7 known environment failures; frontend all pass; build exits 0.

- [ ] **Step 5: Commit and push**

```bash
git add -A
git commit -m "docs: document the local VideoSkip catalogue mirror

Part of the local catalogue mirror work"
git push origin main
```

Do not open, edit or comment on any upstream GitHub issue or PR.
