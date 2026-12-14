"""Run ffmpeg over source media: frame extraction for the scanner and preview clips for the UI."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import json
import os
import shutil
import sys
from pathlib import Path
from typing import AsyncGenerator

from .logger import get_logger

logger = get_logger(__name__)

_FFMPEG_BIN: str = "ffmpeg"
# 0 leaves ffmpeg's default (one thread per core); a positive value caps each
# decode/encode process, which matters when several scan workers run at once.
_FFMPEG_THREADS = 0

# Known locations where media servers bundle ffmpeg/ffprobe
_FFMPEG_SEARCH_PATHS = [
    r"D:\ffmpeg\ffmpeg-8.1-essentials_build\bin\ffmpeg.exe",
    r"C:\Program Files\Jellyfin\Server\ffmpeg.exe",
    r"C:\Bazarr\bin\Windows\amd64\ffmpeg\ffmpeg.exe",
]
_FFPROBE_SEARCH_PATHS = [
    r"D:\ffmpeg\ffmpeg-8.1-essentials_build\bin\ffprobe.exe",
    r"C:\Program Files\Jellyfin\Server\ffprobe.exe",
    r"C:\Bazarr\bin\Windows\amd64\ffmpeg\ffprobe.exe",
]


def set_ffmpeg_threads(threads: int) -> None:
    """Cap threads per ffmpeg process; 0 restores the ffmpeg default."""
    global _FFMPEG_THREADS
    _FFMPEG_THREADS = max(0, int(threads or 0))


def _thread_args() -> list[str]:
    return ["-threads", str(_FFMPEG_THREADS)] if _FFMPEG_THREADS > 0 else []


def _find_bin(name: str, search_paths: list[str]) -> str:
    found = shutil.which(name)
    if found:
        return found
    for p in search_paths:
        if Path(p).exists():
            return p
    return name  # fall back to bare name, will fail gracefully


_FFMPEG_BIN = _find_bin("ffmpeg", _FFMPEG_SEARCH_PATHS)
_FFPROBE_BIN = _find_bin("ffprobe", _FFPROBE_SEARCH_PATHS)


def ffmpeg_bin() -> str:
    """The resolved ffmpeg executable used for scans and previews."""
    return _FFMPEG_BIN


def check_ffmpeg() -> bool:
    return Path(_FFMPEG_BIN).exists() or shutil.which("ffmpeg") is not None


# Upper bound on one preview render; a 10-minute 4K clip in software still fits.
CLIP_TIMEOUT_S = 300


def _clip_cmd(file_path: str, start_ms: int, duration_ms: int, out_path: str, hardware: bool) -> list[str]:
    """ffmpeg arguments for one preview clip: H.264/AAC MP4, at most 720p."""
    decode = ["-hwaccel", "videotoolbox"] if hardware else []
    # VideoToolbox is rate-controlled by bitrate; 3 Mbit/s is ample for 720p.
    encode = (["-c:v", "h264_videotoolbox", "-b:v", "3M"] if hardware
              else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"])
    return [
        _FFMPEG_BIN, "-loglevel", "error", "-y",
        *_thread_args(),
        *decode,
        "-ss", f"{max(start_ms, 0) / 1000.0:.3f}",
        "-i", file_path,
        "-t", f"{duration_ms / 1000.0:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", "scale=-2:'min(720,ih)'",
        *encode, "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ac", "2", "-b:a", "128k",
        # moov atom first, so a browser can start playing and seek by byte range.
        "-movflags", "+faststart",
        "-f", "mp4", out_path,
    ]


async def render_clip(file_path: str, start_ms: int, duration_ms: int, out_path: Path) -> bool:
    """Write a browser-playable MP4 of one window of *file_path* to *out_path*.

    The source is transcoded rather than remuxed: containers (mkv) and codecs
    (HEVC, AC3, DTS) vary per file and browsers support only some of them, while
    H.264/AAC in MP4 plays everywhere. On macOS the VideoToolbox hardware decoder
    and encoder are tried first (about 3x faster on 4K HEVC), then libx264.
    Written to a temporary name and renamed, so a half-written clip is never served.
    """
    tmp = out_path.with_name(out_path.name + ".part")
    attempts = [True, False] if sys.platform == "darwin" else [False]
    for hardware in attempts:
        cmd = _clip_cmd(file_path, start_ms, duration_ms, str(tmp), hardware)
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=CLIP_TIMEOUT_S)
        except asyncio.TimeoutError:
            await reap_process(proc)
            logger.warning("Preview render timed out for %s", file_path)
            tmp.unlink(missing_ok=True)
            return False
        if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
            tmp.replace(out_path)
            return True
        logger.info(
            "Preview render (%s) failed for %s: %s",
            "videotoolbox" if hardware else "libx264", file_path,
            stderr.decode(errors="replace")[:200],
        )
        tmp.unlink(missing_ok=True)
    return False


# Hover previews (#114): a silent loop of at most HOVER_LOOP_S, made by speeding
# the segment up. 320 px / 12 fps / CRF 30 H.264 averages ~20 KB, against ~470 KB
# for a 240 px GIF of the same segment.
HOVER_LOOP_S = 5.0
HOVER_WIDTH = 320
HOVER_FPS = 12
# Long segments are cut to their first minute: decoding more costs time and the
# loop is already sped up past the point of following it.
HOVER_SOURCE_MAX_MS = 60_000
HOVER_TIMEOUT_S = 180
# Keeps one render from competing with running scans for every core.
HOVER_THREADS = 2


def _hover_cmd(file_path: str, start_ms: int, duration_ms: int, out_path: str, hardware: bool) -> list[str]:
    """ffmpeg arguments for one hover preview: silent, sped-up, small H.264 MP4."""
    duration_ms = min(max(duration_ms, 1000), HOVER_SOURCE_MAX_MS)
    speed = max(1.0, duration_ms / 1000.0 / HOVER_LOOP_S)
    return [
        _FFMPEG_BIN, "-loglevel", "error", "-y",
        "-threads", str(HOVER_THREADS),
        *(["-hwaccel", "auto"] if hardware else []),
        "-ss", f"{max(start_ms, 0) / 1000.0:.3f}",
        "-t", f"{duration_ms / 1000.0:.3f}",
        "-i", file_path,
        "-an", "-sn",
        "-vf", f"setpts=PTS/{speed:.3f},fps={HOVER_FPS},scale={HOVER_WIDTH}:-2",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
        "-threads", str(HOVER_THREADS),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-f", "mp4", out_path,
    ]


async def render_hover_clip(file_path: str, start_ms: int, duration_ms: int, out_path: Path) -> bool:
    """Write the hover preview of one segment to *out_path*; False if it failed.

    Hardware decoding is tried first and software second, as for scans. Written
    to a temporary name and renamed, so a half-written file is never served.
    """
    tmp = out_path.with_name(out_path.name + ".part")
    for hardware in (True, False):
        cmd = _hover_cmd(file_path, start_ms, duration_ms, str(tmp), hardware)
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=HOVER_TIMEOUT_S)
        except asyncio.TimeoutError:
            await reap_process(proc)
            logger.warning("Hover preview timed out for %s", file_path)
            tmp.unlink(missing_ok=True)
            return False
        # ffmpeg exits 0 with a tiny video-less file when the window lies past the end of
        # the source, so a clean exit alone does not mean there is a preview.
        if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0 and await _has_video_stream(tmp):
            tmp.replace(out_path)
            return True
        logger.info(
            "Hover preview (%s decode) failed for %s: %s",
            "hardware" if hardware else "software", file_path,
            stderr.decode(errors="replace")[:200],
        )
        tmp.unlink(missing_ok=True)
    return False


async def extract_frame(file_path: str, offset_ms: int) -> bytes | None:
    """Return JPEG bytes of one frame at *offset_ms*, or None on failure."""
    offset_s = offset_ms / 1000.0
    cmd = [
        _FFMPEG_BIN,  # resolved at startup
        "-loglevel", "error",
        "-ss", str(offset_s),
        "-i", file_path,
        "-frames:v", "1",
        "-vf", "scale=320:-1",   # resize for faster inference
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "pipe:1",
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
        if proc.returncode != 0 or not stdout:
            logger.debug("ffmpeg error at %dms: %s", offset_ms, stderr.decode(errors="replace")[:200])
            return None
        return stdout
    except asyncio.TimeoutError:
        logger.warning("ffmpeg timed out at offset %dms for %s", offset_ms, file_path)
        await reap_process(proc)
        return None
    except Exception as exc:
        logger.warning("Frame extraction error: %s", exc)
        if proc.returncode is None:
            await reap_process(proc)
        return None


# Silence from ffmpeg for this long means it is stuck rather than slow: software
# decoding of 4K HEVC under load can take several seconds per sampled frame.
FRAME_STALL_TIMEOUT_S = 180


class FrameStreamStalled(RuntimeError):
    """ffmpeg stopped producing frames before the end of the file."""

    def __init__(self, message: str, offset_ms: int = 0) -> None:
        super().__init__(message)
        # The next frame ffmpeg owed us: where a retry can pick the stream up again.
        self.offset_ms = offset_ms


# After both decoders stall at one spot, a bounded skip keeps the rest of the film
# scannable: a corrupt GOP or a dead network read must not cost the whole title.
STALL_SKIP_MS = 15_000
MAX_STALL_SKIPS = 3


async def _resilient_frames(
    file_path: str, step_ms: int, duration_ms: int, size: int, hardware: bool,
    start_ms: int = 0, length_ms: int | None = None,
) -> AsyncGenerator[tuple[int, bytes | None], None]:
    """_frame_stream that recovers from a stalled decoder instead of failing at once.

    A hardware decoder that stalls mid-file is retried in software from the stall:
    only an attempt that produced nothing at all used to be retried, so one hung
    frame lost the whole title. If software stalls too, a bounded window is skipped
    and scanning continues; the unscanned range is logged as an error. The stall is
    raised once the skips are used up, so an unreadable file is never saved complete.
    """
    end_ms = start_ms + length_ms if length_ms is not None else duration_ms
    pos = start_ms
    hw = hardware
    skips = 0
    while True:
        produced = False
        try:
            async with aclosing(_frame_stream(
                file_path, step_ms, duration_ms, size, hw, pos,
                end_ms - pos if (pos or length_ms is not None) else None,
            )) as stream:
                async for item in stream:
                    produced = True
                    yield item
        except FrameStreamStalled as exc:
            pos = max(pos, min(exc.offset_ms, end_ms))
            if hw:
                logger.warning(
                    "Hardware decoding stalled at %d ms of %s; retrying the rest in software",
                    pos, file_path,
                )
                hw = False
                continue
            if skips >= MAX_STALL_SKIPS:
                raise
            skips += 1
            skip_to = min(pos + STALL_SKIP_MS, end_ms)
            logger.error(
                "ffmpeg stalled at %d ms of %s with no frames for %d s; skipping to %d ms "
                "(%d ms unscanned, skip %d/%d)",
                pos, file_path, FRAME_STALL_TIMEOUT_S, skip_to, skip_to - pos, skips, MAX_STALL_SKIPS,
            )
            if skip_to >= end_ms:
                return
            pos = skip_to
            continue
        # The stream ended. A hardware decoder that produced nothing (EOF, not a
        # stall) is retried in software from the start, as before.
        if hw and not produced and pos == start_ms:
            logger.info("Hardware decoding gave no frames for %s; retrying in software", file_path)
            hw = False
            continue
        return


async def extract_frames_batch(
    file_path: str,
    step_ms: int,
    duration_ms: int,
    size: int = 320,
    hardware: bool = False,
) -> AsyncGenerator[tuple[int, bytes | None], None]:
    """Yield (offset_ms, jpeg_bytes) for every step_ms interval via one ffmpeg process.

    Uses a single ffmpeg invocation with the fps filter rather than spawning a new
    process per frame. On Windows this eliminates ~200-500 ms of process-creation
    overhead per frame. While NudeNet runs in the thread pool between yields, the
    event loop continues draining ffmpeg's stdout pipe, so extraction and inference
    overlap naturally.

    Splits the MJPEG pipe stream on JPEG SOI (FF D8) / EOI (FF D9) markers.
    The generator's finally block kills the ffmpeg process if the caller breaks
    early (skip/pause/window exit).

    Yields None for offset_ms values where ffmpeg produced no frame (e.g. the video
    ended earlier than duration_ms indicated).

    Frames are scaled so their longest side is *size*, keeping aspect ratio. NudeNet
    pads each frame to a square and resizes it to the model's input size, so this
    should equal that size: smaller starves the model of detail, larger is wasted.

    With *hardware*, ffmpeg uses whatever hardware decoder the host offers
    (-hwaccel auto: VideoToolbox, VAAPI, NVDEC, D3D11...) and decodes in software
    where there is none. A hardware decoder that yields no frames, or that stalls
    mid-file, is retried in software from the stall.

    Raises FrameStreamStalled if ffmpeg goes silent mid-file and the bounded
    recovery is used up, so the scan fails visibly instead of being saved as
    complete with the rest of the film unscanned.
    """
    async with aclosing(_resilient_frames(file_path, step_ms, duration_ms, size, hardware)) as stream:
        async for item in stream:
            yield item


async def extract_frames_window(
    file_path: str,
    start_ms: int,
    length_ms: int,
    step_ms: int,
    size: int = 320,
    hardware: bool = False,
) -> AsyncGenerator[tuple[int, bytes | None], None]:
    """Yield (offset_ms, jpeg_bytes) every step_ms across [start_ms, start_ms + length_ms).

    Like extract_frames_batch but for one short window: ffmpeg seeks to the window
    instead of decoding from the start, so re-sampling a flagged scene costs time
    proportional to the scene, not to the film (#133). Offsets are absolute positions in
    *file_path*. A hardware decoder that yields nothing or stalls is retried in software.
    """
    end_ms = start_ms + length_ms
    async with aclosing(_resilient_frames(
        file_path, step_ms, end_ms, size, hardware, start_ms, length_ms,
    )) as stream:
        async for item in stream:
            yield item


# Bound on draining a killed process's pipes; ffmpeg dies at once, so this only guards
# against a pipe that never reports EOF.
REAP_TIMEOUT_S = 10.0


async def reap_process(proc: asyncio.subprocess.Process) -> None:
    """Kill *proc* if it is still running and wait for it without hanging (#218).

    asyncio's wait() (CPython 3.12) returns only after every pipe has disconnected. A stdout
    pipe left unread is paused once its buffer fills and never sees EOF, so a bare wait()
    after kill() can block forever. communicate() reads the pipes to EOF, which lets them close.
    """
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.communicate(), timeout=REAP_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.warning("Process %s did not close its pipes after kill; leaving it to the event loop", proc.pid)


async def _frame_stream(
    file_path: str, step_ms: int, duration_ms: int, size: int, hardware: bool,
    start_ms: int = 0, length_ms: int | None = None,
) -> AsyncGenerator[tuple[int, bytes | None], None]:
    """One ffmpeg run of extract_frames_batch (or, with start_ms/length_ms, of one window)."""
    # Express step as a rational fps fraction to avoid float rounding (e.g. 1000/5000).
    fps_str = f"1000/{step_ms}"
    cmd = [
        _FFMPEG_BIN,
        "-loglevel", "error",
        *_thread_args(),
        *(["-hwaccel", "auto"] if hardware else []),
        *(["-ss", f"{start_ms / 1000:.3f}"] if start_ms else []),
        "-i", file_path,
        *(["-t", f"{length_ms / 1000:.3f}"] if length_ms is not None else []),
        "-vf", f"fps={fps_str},scale={size}:{size}:force_original_aspect_ratio=decrease:force_divisible_by=2",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "pipe:1",
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    buffer = bytearray()
    offset_ms = start_ms
    # SOI / EOI byte sequences that delimit each JPEG in the MJPEG stream.
    SOI = b"\xff\xd8"
    EOI = b"\xff\xd9"

    try:
        while True:
            try:
                chunk = await asyncio.wait_for(proc.stdout.read(131_072), timeout=FRAME_STALL_TIMEOUT_S)
            except asyncio.TimeoutError:
                raise FrameStreamStalled(
                    f"ffmpeg produced no frames for {FRAME_STALL_TIMEOUT_S:.0f}s at {offset_ms} ms of {file_path}",
                    offset_ms,
                ) from None
            if not chunk:
                break
            buffer.extend(chunk)

            # Extract every complete JPEG frame that has arrived in the buffer.
            while True:
                soi = buffer.find(SOI)
                if soi == -1:
                    buffer.clear()
                    break
                eoi = buffer.find(EOI, soi + 2)
                if eoi == -1:
                    # Incomplete frame — keep from SOI, wait for more data.
                    if soi > 0:
                        del buffer[:soi]
                    break
                frame = bytes(buffer[soi : eoi + 2])
                del buffer[: eoi + 2]
                if offset_ms <= duration_ms:
                    yield offset_ms, frame
                    offset_ms += step_ms
    finally:
        # shield: closing the generator on a skip must not leave ffmpeg unreaped if the
        # closing task is itself cancelled.
        await asyncio.shield(reap_process(proc))


def locate_in_parts(parts: list[str], durations_ms: list[int], start_ms: int, end_ms: int) -> tuple[str, int, int]:
    """Map an absolute window of a multi-part title to (part file, part-local start, duration).

    Segment times run across all parts joined end to end (the scanner adds each part's
    offset). A window that spans a join is cut at the end of the part it starts in.
    Past the last part there is nothing to map to, so the first file and the absolute
    time are returned unchanged (what a single-file title would get).
    """
    offset = 0
    for part, duration in zip(parts, durations_ms):
        if start_ms < offset + duration:
            local_start = start_ms - offset
            return part, local_start, min(end_ms - offset, duration) - local_start
        offset += duration
    return parts[0], start_ms, end_ms - start_ms


# Part durations by (path, size, mtime): previews of one title would otherwise
# re-probe every part each time. Capped: a replaced file leaves its old
# (size, mtime) key behind, so without a bound this grows for the process life.
_part_duration_cache: dict[tuple[str, int, int], int] = {}
_PART_DURATION_CACHE_MAX = 4096


async def _part_duration_ms(path: str) -> int | None:
    try:
        st = await asyncio.to_thread(os.stat, path)
        key = (path, st.st_size, int(st.st_mtime))
    except OSError:
        return await get_duration_ms(path)
    if key not in _part_duration_cache:
        duration = await get_duration_ms(path)
        if not duration:
            return None
        if len(_part_duration_cache) >= _PART_DURATION_CACHE_MAX:
            _part_duration_cache.clear()
        _part_duration_cache[key] = duration
    return _part_duration_cache[key]


async def resolve_window(file_path: str, part_files: str | None, start_ms: int, end_ms: int) -> tuple[str, int, int]:
    """Return (file, local start, duration) to cut a segment's window from its title's media.

    *part_files* is the scan job's JSON list of parts. A title with one file (or none
    recorded) is returned as is, without probing. If a part's duration cannot be read
    the window falls back to the first file, as before part-awareness.
    """
    try:
        parts = json.loads(part_files) if part_files else []
    except ValueError:
        parts = []
    if len(parts) < 2:
        return file_path, start_ms, end_ms - start_ms
    durations: list[int] = []
    for part in parts:
        duration = await _part_duration_ms(part)
        if not duration:
            return file_path, start_ms, end_ms - start_ms
        durations.append(duration)
    return locate_in_parts(parts, durations, start_ms, end_ms)


async def _has_video_stream(path: Path) -> bool:
    """True if ffprobe finds a video stream in *path*."""
    proc = await asyncio.create_subprocess_exec(
        _FFPROBE_BIN, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_type",
        "-of", "csv=p=0", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
    except Exception:
        if proc.returncode is None:
            await reap_process(proc)
        return False
    return b"video" in stdout


async def get_duration_ms(file_path: str) -> int | None:
    """Return video duration in milliseconds using ffprobe."""
    ffprobe = _FFPROBE_BIN
    if not Path(ffprobe).exists() and not shutil.which(ffprobe):
        logger.error("ffprobe not found. Checked: %s", ffprobe)
        return None
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path,
    ]
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        duration_s = float(stdout.strip())
        return int(duration_s * 1000)
    except asyncio.TimeoutError:
        # wait_for cancels communicate() but leaves ffprobe running; reap it so
        # a hung probe does not outlive the scan (or accumulate per title).
        if proc is not None:
            await reap_process(proc)
    except Exception:
        if proc is not None and proc.returncode is None:
            await reap_process(proc)
    # Some muxers (WEB-DL MKVs) write no duration in the header (#225); the last video
    # packet's timestamp gives it. This may read the whole file, hence the long timeout.
    cmd = [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-read_intervals", "999999", "-show_entries", "packet=pts_time",
        "-of", "csv=p=0", file_path,
    ]
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        times = [float(t) for t in stdout.split() if t.strip(b",") and t != b"N/A"]
        return int(max(times) * 1000) if times else None
    except asyncio.TimeoutError:
        await reap_process(proc)
        return None
    except Exception:
        if proc is not None and proc.returncode is None:
            await reap_process(proc)
        return None
