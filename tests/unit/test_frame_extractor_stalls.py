"""Decoder stall recovery in the frame stream (fake ffmpeg, no media needed)."""

from __future__ import annotations

import pytest

from cleanplex import frame_extractor


async def _collect(gen):
    return [x async for x in gen]


async def test_a_mid_stream_hardware_stall_resumes_in_software(monkeypatch):
    """The rest of the film is scanned, not lost, when the hardware decoder hangs."""
    calls = []

    async def fake_stream(path, step, dur, size, hardware, start=0, length=None):
        calls.append((hardware, start, length))
        if hardware:
            yield 0, b"a"
            yield 1000, b"b"
            raise frame_extractor.FrameStreamStalled("stuck", 2000)
        yield start, b"c"
        yield start + 1000, b"d"

    monkeypatch.setattr(frame_extractor, "_frame_stream", fake_stream)

    frames = await _collect(frame_extractor.extract_frames_batch("x.mkv", 1000, 4000, 320, hardware=True))

    assert calls == [(True, 0, None), (False, 2000, 2000)]
    assert frames == [(0, b"a"), (1000, b"b"), (2000, b"c"), (3000, b"d")]


async def test_a_mid_stream_hardware_stall_in_a_window_resumes_in_software(monkeypatch):
    calls = []

    async def fake_stream(path, step, dur, size, hardware, start=0, length=None):
        calls.append((hardware, start, length))
        if hardware:
            yield 1000, b"a"
            raise frame_extractor.FrameStreamStalled("stuck", 2000)
        yield start, b"b"

    monkeypatch.setattr(frame_extractor, "_frame_stream", fake_stream)

    frames = await _collect(
        frame_extractor.extract_frames_window("x.mkv", 1000, 3000, 1000, 320, hardware=True)
    )

    assert calls == [(True, 1000, 3000), (False, 2000, 2000)]
    assert frames == [(1000, b"a"), (2000, b"b")]


async def test_a_software_stall_skips_a_bounded_window_and_continues(monkeypatch):
    calls = []

    async def fake_stream(path, step, dur, size, hardware, start=0, length=None):
        calls.append((hardware, start, length))
        if start == 0:
            yield 0, b"a"
            raise frame_extractor.FrameStreamStalled("stuck", 1000)
        yield start, b"b"

    monkeypatch.setattr(frame_extractor, "_frame_stream", fake_stream)

    frames = await _collect(frame_extractor.extract_frames_batch("x.mkv", 1000, 60_000, 320, hardware=False))

    resume = 1000 + frame_extractor.STALL_SKIP_MS
    assert calls == [(False, 0, None), (False, resume, 60_000 - resume)]
    assert frames == [(0, b"a"), (resume, b"b")]


async def test_stalls_after_the_last_skip_still_fail_the_stream(monkeypatch):
    async def fake_stream(path, step, dur, size, hardware, start=0, length=None):
        raise frame_extractor.FrameStreamStalled("stuck", start)
        yield  # pragma: no cover

    monkeypatch.setattr(frame_extractor, "_frame_stream", fake_stream)

    with pytest.raises(frame_extractor.FrameStreamStalled):
        await _collect(frame_extractor.extract_frames_batch("x.mkv", 1000, 10**9, 320, hardware=False))
