"""Detection runs on a pool sized to the scan workers (issue #103)."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

import cleanplex.scanner as scanner


@pytest.fixture(autouse=True)
def no_pool_leak():
    yield
    scanner._replace_inference_pool(None)


class _Gate:
    """Worker that blocks until released, recording concurrency deterministically.

    Replaces wall-clock sleeps: tests observe `started`/`two_active` events
    instead of hoping a sleep was long enough for threads to overlap.
    """

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()
        self.two_active = threading.Event()
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def __call__(self, _):
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.started.set()
            if self.active >= 2:
                self.two_active.set()
        self.release.wait(timeout=10)  # deadlock guard only; tests always set it
        with self._lock:
            self.active -= 1
        return threading.get_ident()


async def test_inference_uses_at_most_scan_workers_threads():
    """Regression: the default pool's 16 threads each loaded its own model copy."""
    scanner._replace_inference_pool(2)
    gate = _Gate()

    task = asyncio.ensure_future(
        asyncio.gather(*(scanner._infer(gate, i) for i in range(40)))
    )
    await asyncio.to_thread(gate.two_active.wait)
    gate.release.set()
    threads = await task

    assert gate.two_active.is_set()
    assert gate.max_active == 2
    assert len(set(threads)) <= 2


async def test_replacing_the_pool_starts_fresh_threads_and_stops_the_old_ones():
    scanner._replace_inference_pool(1)
    gate1 = _Gate()
    gate1.release.set()
    first = await scanner._infer(gate1, 0)
    old_pool = scanner._inference_pool

    scanner._replace_inference_pool(1)
    gate2 = _Gate()
    gate2.release.set()
    second = await scanner._infer(gate2, 0)

    assert old_pool._shutdown is True
    assert first != second


async def test_without_a_pool_inference_still_runs():
    scanner._replace_inference_pool(None)
    gate = _Gate()
    gate.release.set()

    assert isinstance(await scanner._infer(gate, 0), int)


def _which_thread(_):
    return threading.get_ident()


async def test_idle_pool_is_replaced_so_its_models_are_freed():
    """#220: models live in the pool's threads, so an idle pool must be swapped out."""
    scanner._replace_inference_pool(1)
    await scanner._infer(_which_thread, 0)
    old_pool = scanner._inference_pool
    assert not scanner.release_idle_models(now=time.monotonic())  # just used
    assert scanner.release_idle_models(now=time.monotonic() + scanner.MODEL_IDLE_RELEASE_S + 1)
    assert scanner._inference_pool is not old_pool
    assert scanner._inference_pool._max_workers == 1
    # A fresh pool holds nothing, so it is not released again until it is used.
    assert not scanner.release_idle_models(now=time.monotonic() + 10 * scanner.MODEL_IDLE_RELEASE_S)


async def test_pool_is_not_released_while_inference_is_running():
    scanner._replace_inference_pool(1)
    gate = _Gate()

    task = asyncio.create_task(scanner._infer(gate, 0))
    await asyncio.to_thread(gate.started.wait)
    old_pool = scanner._inference_pool
    assert not scanner.release_idle_models(now=time.monotonic() + 10 * scanner.MODEL_IDLE_RELEASE_S)
    assert scanner._inference_pool is old_pool
    gate.release.set()
    await task


async def test_unused_pool_is_never_released():
    scanner._replace_inference_pool(1)
    assert not scanner.release_idle_models(now=time.monotonic() + 10 * scanner.MODEL_IDLE_RELEASE_S)
