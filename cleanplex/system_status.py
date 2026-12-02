"""System health and cache usage for the Status page."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from . import database as db
from . import ort_runtime
from .paths import data_dir, data_path

CACHE_DIRS = {
    "models": "models",
    "thumbnails": "thumbnails",
    "posters": "posters",
    "previews": "previews",
    "hover": "hover",
    "feedback": "feedback",
}
CLEARABLE = {key for key in CACHE_DIRS if key != "models"}


def _tree(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    files = 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
                files += 1
            except OSError:
                continue
    return files, total


async def cache_usage() -> dict:
    """Return file counts and byte sizes for every cache directory."""
    out = {}
    for name, relative in CACHE_DIRS.items():
        files, size = await asyncio.to_thread(_tree, data_path(relative))
        out[name] = {"files": files, "bytes": size}
    return out


async def status() -> dict:
    """Return process, inference, queue and storage status."""
    usage = shutil.disk_usage(data_dir())
    queued = await db.count_queued_scan_jobs()
    scanning = await db.get_scanning_guids()
    return {
        "data_dir": str(data_dir()),
        "disk": {"total": usage.total, "used": usage.used, "free": usage.free},
        "inference": {
            "active_provider": ort_runtime.active_provider(),
            "providers": ort_runtime.providers(),
            "cuda_available": "CUDAExecutionProvider" in ort_runtime.providers(),
        },
        "queue": {"queued": queued, "scanning": len(scanning)},
        "cache": await cache_usage(),
    }


async def clear_cache(kind: str) -> dict:
    """Delete one cache directory's contents; models are never cleared."""
    if kind not in CLEARABLE:
        raise ValueError(f"Cannot clear cache {kind!r}")
    path = data_path(CACHE_DIRS[kind])
    await asyncio.to_thread(shutil.rmtree, path, True)
    path.mkdir(parents=True, exist_ok=True)
    return await cache_usage()
