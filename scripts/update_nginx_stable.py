"""Update the pinned nginx stable version in both Dockerfiles.

Reads the official stable package indexes, selects the newest nginx package for
each distribution, and rewrites the matching ARG NGINX_VERSION line. Exits 0
with no changes when both pins are current, so a scheduled workflow can use the
working-tree diff to decide whether to open a PR.
"""

from __future__ import annotations

import gzip
import re
import sys
import urllib.request
from pathlib import Path

REPOS = {
    "Dockerfile": (
        "https://nginx.org/packages/debian/dists/bookworm/nginx/binary-amd64/Packages.gz",
        "~bookworm",
    ),
    "Dockerfile.gpu": (
        "https://nginx.org/packages/ubuntu/dists/noble/nginx/binary-amd64/Packages.gz",
        "~noble",
    ),
}
_ARG = re.compile(r"^ARG NGINX_VERSION=(?P<version>\S+)\s*$", re.MULTILINE)


def _versions(url: str) -> list[str]:
    with urllib.request.urlopen(url, timeout=30) as response:
        raw = gzip.decompress(response.read()).decode("utf-8", errors="replace")
    versions: list[str] = []
    for block in raw.split("\n\n"):
        if not re.search(r"^Package:\s*nginx\s*$", block, re.MULTILINE):
            continue
        match = re.search(r"^Version:\s*(\S+)\s*$", block, re.MULTILINE)
        if match:
            versions.append(match.group(1))
    return versions


def _version_key(value: str) -> tuple[int, int, int, str]:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        return (0, 0, 0, value)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)), value)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    for dockerfile, (url, suffix) in REPOS.items():
        versions = [v for v in _versions(url) if v.endswith(suffix)]
        if not versions:
            print(f"{dockerfile}: no stable nginx package found at {url}", file=sys.stderr)
            return 1
        latest = max(versions, key=_version_key)
        path = root / dockerfile
        text = path.read_text(encoding="utf-8")
        match = _ARG.search(text)
        if not match:
            print(f"{dockerfile}: ARG NGINX_VERSION not found", file=sys.stderr)
            return 1
        if match.group("version") == latest:
            print(f"{dockerfile}: {latest} is current")
            continue
        path.write_text(
            text[:match.start()] + f"ARG NGINX_VERSION={latest}" + text[match.end():],
            encoding="utf-8",
        )
        print(f"{dockerfile}: {match.group('version')} -> {latest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
