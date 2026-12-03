"""Watched-folder importer for user-supplied skip files."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

from . import database as db
from . import events, importers
from .config import Config
from .importers._common import ParseError
from .logger import get_logger

logger = get_logger(__name__)

SUFFIXES = {".skp", ".edl", ".mcf", ".txt"}
MAX_FILES_PER_TICK = 20
CHECK_SECONDS = 60
_TITLE_RE = re.compile(r"^(?P<title>.+?)(?:\s*\((?P<year>\d{4})\))?$")


def _parse_name(stem: str) -> tuple[str, int | None]:
    match = _TITLE_RE.match(stem.strip())
    if not match:
        return stem.strip(), None
    return match.group("title").strip(), int(match.group("year")) if match.group("year") else None


def _match_job(path: Path) -> tuple[str, int | None]:
    title, year = _parse_name(path.stem)
    sidecar = path.with_suffix(".json")
    if sidecar.exists():
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            if data.get("title"):
                title = str(data["title"])
            year = int(data["year"]) if data.get("year") else year
        except (OSError, ValueError, TypeError):
            pass
    return title, year


async def _import_one(path: Path) -> dict:
    module = importers.PARSERS.get(path.suffix.lower())
    if module is None:
        return {"status": "skipped", "error": "unsupported suffix", "imported": 0}
    title, year = _match_job(path)
    matches = await db.find_scan_jobs_by_title(title, year)
    if not matches:
        return {"status": "skipped", "error": "no matching title", "imported": 0}
    if len(matches) > 1:
        return {"status": "skipped", "error": "ambiguous title; add a year or sidecar", "imported": 0}
    job = matches[0]
    try:
        segments = module.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ParseError) as exc:
        return {"status": "error", "error": str(exc), "imported": 0}
    imported = await db.insert_segments_bulk(
        job["plex_guid"], job.get("title") or "", segments, module.SOURCE
    )
    await db.merge_segments_for_guid(job["plex_guid"])
    events.publish("segments_changed", guid=job["plex_guid"])
    return {"status": "done", "error": "", "imported": imported}


async def scan_once() -> dict:
    """Import up to MAX_FILES_PER_TICK new files from the configured folder."""
    raw = (await db.get_setting("import_watch_dir", "") or "").strip()
    if not raw:
        return {"enabled": False, "scanned": 0, "imported": 0, "errors": []}
    root = Path(raw).resolve()
    allowed = Path(os.environ.get("CLEANPLEX_IMPORT_ROOT", os.environ.get("CLEANPLEX_DATA", "/data"))).resolve()
    if root != allowed and allowed not in root.parents:
        return {"enabled": True, "scanned": 0, "imported": 0,
                "errors": [f"Watched folder must be inside {allowed}"]}
    if not root.is_dir():
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {"enabled": True, "scanned": 0, "imported": 0,
                    "errors": [f"Could not create watched folder {root}: {exc}"]}
    done = root / "done"
    done.mkdir(exist_ok=True)
    seen = 0
    imported = 0
    errors: list[str] = []
    for path in sorted(root.iterdir()):
        if seen >= MAX_FILES_PER_TICK:
            break
        if not path.is_file() or path.suffix.lower() not in SUFFIXES or path.name.startswith("."):
            continue
        seen += 1
        stat = path.stat()
        previous = await db.get_import_watch_seen(str(path))
        if previous and int(previous["size"]) == stat.st_size and int(previous["mtime"]) == int(stat.st_mtime):
            continue
        result = await _import_one(path)
        await db.upsert_import_watch_seen(
            str(path), stat.st_size, int(stat.st_mtime),
            result["status"], result.get("error", ""), int(result.get("imported") or 0),
        )
        if result["status"] == "done":
            imported += int(result.get("imported") or 0)
            try:
                path.replace(done / path.name)
            except OSError as exc:
                errors.append(f"{path.name}: could not move to done/: {exc}")
        elif result.get("error"):
            errors.append(f"{path.name}: {result['error']}")
    return {"enabled": True, "scanned": seen, "imported": imported, "errors": errors[:10]}


async def import_watch_supervisor(stop: asyncio.Event) -> None:
    """Check the watched folder periodically inside the scan window."""
    while not stop.is_set():
        try:
            if (await db.get_setting("import_watch_dir", "") or "").strip():
                if (await Config.load()).is_scan_window():
                    result = await scan_once()
                    if result.get("imported"):
                        logger.info("Watched import applied %d segment(s)", result["imported"])
        except Exception as exc:  # noqa: BLE001 - a bad file must not stop the app
            logger.warning("Watched import failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), CHECK_SECONDS)
        except asyncio.TimeoutError:
            pass
