"""System health and cache usage for the System page."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from . import database as db
from . import events, ort_runtime
from .paths import data_dir, data_path

CACHE_DIRS = {
    "models": "models",
    "thumbnails": "thumbnails",
    "posters": "posters",
    "previews": "previews",
    "hover": "hover",
    "feedback": "feedback",
}
# Feedback frames are owned by feedback rows and train the verifier; deleting them
# leaves dangling references and loses user corrections. Only true caches are clearable.
CLEARABLE = {key for key in CACHE_DIRS if key not in {"models", "feedback"}}

# Walking every cache can touch tens of thousands of files. The page polls every
# ten seconds, so the sizes are reused for a minute and the Refresh button forces
# a fresh walk.
CACHE_TTL_S = 60.0
_cache_usage: tuple[float, dict] | None = None
_STARTED = time.monotonic()


def _tree(path: Path) -> tuple[int, int]:
    """Return (file count, bytes) for a directory tree, ignoring unreadable entries."""
    if not path.exists():
        return 0, 0
    files = 0
    total = 0
    for item in path.rglob("*"):
        if not item.is_file():
            continue
        try:
            total += item.stat().st_size
            files += 1
        except OSError:
            continue
    return files, total


def _disk() -> dict:
    """Disk usage for the data volume; falls back to the nearest existing parent."""
    path = data_dir()
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return {"total": usage.total, "used": usage.used, "free": usage.free}


def _memory() -> dict | None:
    """Return physical memory totals from /proc, or None where it is unavailable."""
    try:
        lines = Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    values: dict[str, int] = {}
    for line in lines:
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            try:
                values[name] = int(parts[0]) * 1024
            except ValueError:
                continue
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", 0)
    if not total:
        return None
    return {"total": total, "used": max(0, total - available), "available": available}


@lru_cache(maxsize=1)
def _hwaccels() -> tuple[str, ...]:
    """Return the ffmpeg hardware decoders this image advertises, such as cuda/vaapi."""
    from .frame_extractor import ffmpeg_bin

    try:
        proc = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-hwaccels"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    if proc.returncode != 0:
        return ()
    # The first line is "Hardware acceleration methods:".
    return tuple(line.strip() for line in proc.stdout.splitlines()[1:] if line.strip())


async def cache_usage(force: bool = False) -> dict:
    """Return file counts and byte sizes for every cache directory."""
    global _cache_usage
    now = time.monotonic()
    if not force and _cache_usage is not None and now - _cache_usage[0] < CACHE_TTL_S:
        return _cache_usage[1]

    sizes = await asyncio.gather(
        *(asyncio.to_thread(_tree, data_path(relative)) for relative in CACHE_DIRS.values())
    )
    out = {
        name: {"files": files, "bytes": size, "clearable": name in CLEARABLE}
        for name, (files, size) in zip(CACHE_DIRS, sizes)
    }
    _cache_usage = (now, out)
    return out


async def status(refresh: bool = False) -> dict:
    """Return process, inference, queue, hardware, storage and cache status."""
    disk, memory, hwaccels = await asyncio.gather(
        asyncio.to_thread(_disk),
        asyncio.to_thread(_memory),
        asyncio.to_thread(_hwaccels),
    )
    queued = await db.count_queued_scan_jobs()
    scanning = await db.get_scanning_version_ids()
    failures = await db.get_recent_scan_failures(5)
    available = ort_runtime.available_providers()
    return {
        "data_dir": str(data_dir()),
        "uptime_s": int(time.monotonic() - _STARTED),
        "disk": disk,
        "memory": memory,
        "load": list(os.getloadavg()) if hasattr(os, "getloadavg") else None,
        "cpu_count": os.cpu_count(),
        "inference": {
            "active_provider": ort_runtime.active_provider(),
            "providers": ort_runtime.providers(),
            "available_providers": available,
            "cuda_available": "CUDAExecutionProvider" in available,
        },
        "ffmpeg": {"hwaccels": list(hwaccels)},
        "queue": {"queued": queued, "scanning": len(scanning)},
        "scans": {"recent_failures": failures},
        "cache": await cache_usage(force=refresh),
    }


async def _reset_dirs(names: tuple[str, ...]) -> None:
    """Empty and recreate cache directories without reporting sizes after each one."""
    for name in names:
        path = data_path(CACHE_DIRS[name])
        await asyncio.to_thread(shutil.rmtree, path, True)
        path.mkdir(parents=True, exist_ok=True)


async def clear_cache(kind: str) -> dict:
    """Delete one cache directory's contents; models are never cleared."""
    global _cache_usage
    if kind not in CLEARABLE:
        raise ValueError(f"Cannot clear cache {kind!r}")
    path = data_path(CACHE_DIRS[kind])
    await asyncio.to_thread(shutil.rmtree, path, True)
    path.mkdir(parents=True, exist_ok=True)
    _cache_usage = None
    return await cache_usage(force=True)


async def reset_scans() -> dict:
    """Delete every segment, return titles to pending and rebuild the scan queue."""
    global _cache_usage
    from . import scanner

    counts = await db.reset_scan_results()
    # Thumbnails, clips and hover previews are derived from the deleted segments.
    await _reset_dirs(("thumbnails", "previews", "hover"))
    _cache_usage = None
    await scanner.rebuild_queue()
    # Every open Browse/segments view is now stale.
    events.publish("segments_changed", guid="")
    events.publish("titles_changed", library_id="")
    events.publish("scanner_changed")
    return {**counts, "cache": await cache_usage(force=True)}


async def reset_models() -> dict:
    """Delete downloaded detection models; the next scan downloads them again."""
    global _cache_usage
    from . import scanner, siglip_detector

    scanner.release_models_now()
    siglip_detector.release_thread_sessions()
    path = data_path("models")
    await asyncio.to_thread(shutil.rmtree, path, True)
    path.mkdir(parents=True, exist_ok=True)
    _cache_usage = None
    return {"cache": await cache_usage(force=True)}
