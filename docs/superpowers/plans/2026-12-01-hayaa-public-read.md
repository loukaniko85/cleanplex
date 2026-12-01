# Hayaa Public Read Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Cleanplex pull community claims anonymously from `/api/v1/public/pull`, apply them through the existing matrix, and stop showing a sign-in prompt in public-read mode.

**Architecture:** Add an unsigned `hayaa.public_pull()` that speaks the existing `{"have": {key: version}}` → `{"views": {...}}` contract; `HayaaPuller.pull_public()` stages those views; `HayaaSyncService.run_sync()` takes a read-only branch when `hayaa_public_read=1` and the instance is not linked. Signed mode is unchanged.

**Tech Stack:** Python 3.11+, httpx, aiosqlite, FastAPI, React/TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-01-hayaa-public-read-design.md`

## Global Constraints

- No upstream GitHub issue, PR or comment.
- No writes in public mode: no describe, push, prove, challenge or vote.
- Reuse `hayaa_sync.models.parse_view`, `db.replace_hayaa_claims` and the existing apply matrix.
- Unknown endpoint (`404`) falls back to the linked path; unlinked falls back to cache-only.
- Keep signed mode behaviour identical when `hayaa_public_read=0`.

## Review Focus

- Public endpoint returns `404` — must log once and not crash the sync loop; test in Task 2.
- Invalid claim range/label — `parse_view` returns `None` and the whole view is dropped; test in Task 2.
- Public mode must not call any signed write; test asserts push/describe/prove are not called.
- Unlinked + public mode must not show sign-in; test in Task 3.
- Rate-limit `429` from the public endpoint must set a pause, not retry in a loop.

---

### Task 1: Unsigned pull client

**Files:**
- Modify: `cleanplex/hayaa.py`
- Test: `tests/unit/test_hayaa_public_pull.py`

**Interfaces:**
- Produces: `async def public_pull(have: dict[str, str]) -> dict` using `get_urls()`, a plain `httpx.AsyncClient`, `User-Agent: Cleanplex/<version>`, and a 30 s timeout.
- Raises `HayaaError` for non-200 except `429`/`503`, which raise `HayaaBusy` with `Retry-After`.

- [ ] **Step 1: Write the failing test** with `httpx.MockTransport` asserting the request path is `/api/v1/public/pull`, the body is `{"have": {"abc": "v1"}}`, and the response is returned unchanged.

- [ ] **Step 2: Run it and watch it fail** (`pytest tests/unit/test_hayaa_public_pull.py -v`).

- [ ] **Step 3: Implement `public_pull`** in `hayaa.py`.

- [ ] **Step 4: Run the test and commit** (`feat: add anonymous Hayaa pull client`).

### Task 2: Public pull path in sync

**Files:**
- Modify: `cleanplex/hayaa_sync/puller.py`, `cleanplex/hayaa_sync/service.py`, `cleanplex/database.py`
- Test: `tests/unit/test_hayaa_public_sync.py`

**Interfaces:**
- `HayaaPuller.pull_public(by_key, known, result) -> list[str]` sends batches of `{key: known.version[:16]}` to `hayaa.public_pull`, stages views with `parse_view`, updates `hayaa_titles` versions and returns changed GUIDs.
- `HayaaSyncService.run_sync` checks `hayaa_public_read` (default `"1"`); when `1` and `not hayaa.is_linked()`, it resolves keys, upserts titles, calls `pull_public`, applies, and returns without touching pusher/prove.

- [ ] **Step 1: Write failing tests** for: public pull stages claims and returns GUIDs; public mode does not call `pusher.push/describe/prove`; `404` raises `NotLinked`/falls back without crashing.

- [ ] **Step 2: Run and watch fail.**

- [ ] **Step 3: Implement the puller method, service branch and `hayaa_public_read` default.**

- [ ] **Step 4: Run the tests and commit** (`feat: sync community claims without sign-in`).

### Task 3: Status/UI and verification

**Files:**
- Modify: `cleanplex/hayaa.py` (`status()`), `frontend/src/components/HayaaPanel.tsx`, `README.md`
- Test: `tests/unit/test_hayaa_public_status.py`, `frontend/src/__tests__/components/HayaaPanel.test.tsx`

**Interfaces:**
- `status()` includes `public_read: bool`.
- When `public_read` is true and not linked, the panel shows “Community read-only” and a Sync button, not “Sign in”.

- [ ] **Step 1: Write the failing status test and panel test.**

- [ ] **Step 2: Run and watch fail.**

- [ ] **Step 3: Implement status field, panel branch and README setting.**

- [ ] **Step 4: Run full `pytest`, `npm test`, `npm run build`; commit and push fork `main`.**

No upstream GitHub action.
