"""Shared data-directory paths.

The container sets HOME=/tmp so it can run on a read-only root filesystem. Any
cache written under Path.home() would then land in the small /tmp tmpfs and
fill it. Everything durable belongs under CLEANPLEX_DATA instead.
"""

from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    """The durable data directory: CLEANPLEX_DATA, else ~/.cleanplex."""
    return Path(os.environ.get("CLEANPLEX_DATA") or (Path.home() / ".cleanplex"))


def data_path(*parts: str) -> Path:
    """A path under the durable data directory."""
    return data_dir().joinpath(*parts)
