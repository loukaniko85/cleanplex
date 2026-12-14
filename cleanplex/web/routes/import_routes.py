"""Import endpoints for externally produced skip files."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ...logger import get_logger
from ... import database as db
from ... import events
from ... import importers
from ... import plex_summary
from ... import segment_files
from ...importers._common import ALL_SEVERITIES, CATEGORIES, ParseError

logger = get_logger(__name__)
router = APIRouter(prefix="/api/segments", tags=["import"])

# An imported file's timings only hold for the cut they were authored against.
# Beyond this difference between the file's implied runtime and the media's own,
# the import is still accepted but flagged, since the user may have a different
# release (theatrical vs extended, PAL speed-up, different edit).
DURATION_TOLERANCE_MS = 5000

# Uploaded skip files are small text documents; anything larger is not one.
MAX_UPLOAD_BYTES = 2 * 1024 * 1024


class AddSegmentPayload(BaseModel):
    plex_guid: str
    start_ms: int
    end_ms: int
    category: str = "nudity"
    severity: str = "high"
    action: str = "skip"
    version_id: int | None = None


class PastePayload(BaseModel):
    plex_guid: str
    text: str
    replace: bool = False
    version_id: int | None = None


def _runtime_warning(segments: list[dict], duration_ms: int) -> str | None:
    """Return a warning when the file's span does not match the media's runtime."""
    if not duration_ms or not segments:
        return None
    implied = max(s["end_ms"] for s in segments)
    if implied > duration_ms + DURATION_TOLERANCE_MS:
        return (
            f"The file's last segment ends at {implied}ms but this title is only "
            f"{duration_ms}ms long. The timings were probably authored against a "
            "different release, so skips may land in the wrong place."
        )
    return None


async def _store(
    plex_guid: str,
    segments: list[dict],
    source: str,
    replace: bool,
    version_id: int | None = None,
) -> dict:
    """Persist parsed segments against a known scan job (or specific version)."""
    job = await db.get_scan_job_by_guid(plex_guid)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown title: {plex_guid}")

    duration_ms = int(job.get("duration_ms") or 0)
    if version_id is not None:
        vjob = await db.get_title_version(version_id)
        if vjob is None or vjob["plex_guid"] != plex_guid:
            raise HTTPException(status_code=404, detail=f"Unknown title version: {version_id}")
        duration_ms = int(vjob.get("duration_ms") or duration_ms)

    if replace:
        if version_id is not None:
            await segment_files.delete_segments_for_version(version_id)
        else:
            await segment_files.delete_segments_for_guid(plex_guid)

    count = await db.insert_segments_bulk(
        plex_guid, job.get("title") or "", segments, source, version_id=version_id
    )
    events.publish("segments_changed", guid=plex_guid)
    plex_summary.refresh_soon(plex_guid)
    logger.info("Imported %d segment(s) for '%s' from %s", count, job.get("title"), source)

    return {
        "imported": count,
        "source": source,
        "title": job.get("title") or "",
        "warning": _runtime_warning(segments, duration_ms),
    }


@router.post("/import")
async def import_skip_file(
    plex_guid: str = Form(...),
    file: UploadFile = File(...),
    replace: bool = Form(False),
    version_id: int | None = Form(None),
):
    """Import a .skp, .edl, .mcf or .txt skip file for one title (or one version)."""
    # Read in chunks and stop at the cap: file.read() would load the whole
    # upload into memory before the size check below could reject it.
    raw = bytearray()
    while chunk := await file.read(1024 * 1024):
        raw.extend(chunk)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=422, detail="Skip file is too large to be one.")
    raw = bytes(raw)

    suffix = Path(file.filename or "").suffix.lower()
    module = importers.PARSERS.get(suffix)
    if module is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported skip file type: {suffix or file.filename!r}. "
                   "Expected .skp, .edl, .mcf or .txt.",
        )

    try:
        segments = module.parse(raw.decode("utf-8", errors="replace"))
    except ParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await _store(plex_guid, segments, module.SOURCE, replace, version_id=version_id)


@router.post("/add")
async def add_segment(payload: AddSegmentPayload):
    """Add one manual segment from a start/end pair."""
    if not 0 <= payload.start_ms < payload.end_ms:
        raise HTTPException(status_code=422, detail="start_ms must be before end_ms")
    if payload.category not in CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Unknown category: {payload.category}")
    if payload.severity not in ALL_SEVERITIES:
        raise HTTPException(status_code=422, detail=f"Unknown severity: {payload.severity}")
    if payload.action not in ("skip", "mute"):
        raise HTTPException(status_code=422, detail="action must be skip or mute")

    job = await db.get_scan_job_by_guid(payload.plex_guid)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown title: {payload.plex_guid}")
    duration_ms = int(job.get("duration_ms") or 0)
    if payload.version_id is not None:
        version = await db.get_title_version(payload.version_id)
        if version is None or version["plex_guid"] != payload.plex_guid:
            raise HTTPException(status_code=404, detail=f"Unknown title version: {payload.version_id}")
        duration_ms = int(version.get("duration_ms") or duration_ms)
    if duration_ms and payload.end_ms > duration_ms + DURATION_TOLERANCE_MS:
        raise HTTPException(
            status_code=422,
            detail=f"end_ms is past the end of this title ({duration_ms}ms)",
        )

    return await _store(
        payload.plex_guid,
        [{
            "start_ms": payload.start_ms,
            "end_ms": payload.end_ms,
            "category": payload.category,
            "severity": payload.severity,
            "action": payload.action,
            "channel": "both",
            "labels": "manual",
        }],
        "manual",
        False,
        version_id=payload.version_id,
    )


@router.post("/import/paste")
async def import_pasted_list(payload: PastePayload):
    """Import a loosely formatted timestamp list pasted by the user."""
    try:
        segments = importers.parse(payload.text, "paste")
    except ParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await _store(payload.plex_guid, segments, "paste", payload.replace, version_id=payload.version_id)


class SubtitleScanPayload(BaseModel):
    plex_guid: str
    replace: bool = False
    version_id: int | None = None


@router.post("/scan-subtitles")
async def scan_subtitles(payload: SubtitleScanPayload):
    """Scan a title's (or version's) subtitles for profanity and store mute segments."""
    from ... import subtitle_scanner

    job = await db.get_scan_job_by_guid(payload.plex_guid)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Unknown title: {payload.plex_guid}")

    file_path = job.get("file_path") or ""
    if payload.version_id is not None:
        vjob = await db.get_title_version(payload.version_id)
        if vjob is None or vjob["plex_guid"] != payload.plex_guid:
            raise HTTPException(status_code=404, detail=f"Unknown title version: {payload.version_id}")
        file_path = vjob.get("file_path") or file_path

    if not file_path:
        raise HTTPException(status_code=422, detail="This title has no file path on disk.")

    if payload.replace:
        if payload.version_id is not None:
            await segment_files.delete_segments_for_version(payload.version_id)
        else:
            await segment_files.delete_segments_for_guid(payload.plex_guid)

    count = await subtitle_scanner.scan_title(
        payload.plex_guid, job.get("title") or "", file_path, version_id=payload.version_id
    )
    plex_summary.refresh_soon(payload.plex_guid)
    return {"imported": count, "source": "subtitles", "title": job.get("title") or ""}
