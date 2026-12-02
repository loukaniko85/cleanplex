"""Shared onnxruntime session options that keep scan workers from oversubscribing the CPU."""

from __future__ import annotations

import os

from .logger import get_logger

logger = get_logger(__name__)

# Set by configure() when the scanner pool starts; 0 means "not configured yet".
_intra_op_threads = 0
# Resolved once per scanner-pool start. The CPU provider is always last so a
# GPU that cannot create a session for a model still lets that model run.
_providers: tuple[str, ...] = ("CPUExecutionProvider",)
_active_provider = "cpu"


def auto_threads(workers: int) -> int:
    """Threads per session that leave about one worker's share of cores for ffmpeg, Plex and the web UI."""
    return max(1, (os.cpu_count() or 4) // (max(1, workers) + 1))


def configure(workers: int, threads: int = 0, device: str | None = None) -> int:
    """Set the thread cap and resolve the inference provider.

    threads=0 derives the cap from workers. device is auto/cpu/cuda; auto picks
    CUDA only when onnxruntime exposes it, and any unavailable request falls back
    to CPU so a scan never fails because the GPU is missing.
    """
    global _intra_op_threads, _providers, _active_provider
    _intra_op_threads = threads if threads > 0 else auto_threads(workers)
    requested = (device or os.environ.get("CLEANPLEX_INFERENCE_DEVICE", "auto")).strip().lower()
    if requested not in ("auto", "cpu", "cuda"):
        logger.warning("Unknown inference device %r; using auto", requested)
        requested = "auto"
    try:
        import onnxruntime as ort
        available = set(ort.get_available_providers())
    except Exception as exc:  # noqa: BLE001 - CPU is a valid fallback
        logger.warning("Could not query onnxruntime providers: %s", exc)
        available = set()
    if requested in ("auto", "cuda") and "CUDAExecutionProvider" in available:
        _providers = ("CUDAExecutionProvider", "CPUExecutionProvider")
        _active_provider = "cuda"
    else:
        _providers = ("CPUExecutionProvider",)
        _active_provider = "cpu"
        if requested == "cuda":
            logger.warning("CUDA requested but onnxruntime has no CUDA provider; using CPU")
    return _intra_op_threads


def providers() -> list[str]:
    """Providers to pass to InferenceSession, GPU first when selected."""
    return list(_providers)


def available_providers() -> list[str]:
    """Providers onnxruntime can create on this host, independent of the selection."""
    try:
        import onnxruntime as ort

        return list(ort.get_available_providers())
    except Exception as exc:  # noqa: BLE001 - status must work without onnxruntime
        logger.debug("Could not query onnxruntime providers: %s", exc)
        return []


def active_provider() -> str:
    """The provider actually selected for the current scanner pool."""
    return _active_provider


def intra_op_threads() -> int:
    return _intra_op_threads or auto_threads(2)


def session_options():
    """SessionOptions with intra-op threads capped and no inter-op parallelism."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = intra_op_threads()
    options.inter_op_num_threads = 1
    # By default the workers busy-wait after every call. A scan calls a session once per frame
    # with decoding in between, so the spinning burned about 6x the CPU of the inference itself
    # (4.26 s against 0.64 s measured, one frame per 50 ms on 4 threads) for no gain (#147).
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options


def lower_process_priority() -> int:
    """Raise this process's niceness by CLEANPLEX_NICE (default 10) so Plex wins CPU contention.

    Scanning is background work: the Plex transcoder and the web UI should get the cores first.
    0 or an unset-able platform (no os.nice, e.g. Windows) leaves the priority alone. Returns the
    niceness now in effect, or 0 when nothing was changed (#147).
    """
    try:
        increment = int(os.environ.get("CLEANPLEX_NICE", "10"))
    except ValueError:
        increment = 10
    if increment <= 0 or not hasattr(os, "nice"):
        return 0
    try:
        return os.nice(increment)
    except OSError as exc:
        logger.warning("Could not lower the process priority: %s", exc)
        return 0


def limit_nudenet_threads(detector, model_path: str = "") -> None:
    """Replace NudeDetector's session with a thread-capped one.

    NudeDetector builds its InferenceSession internally with no options hook, so the
    session is rebuilt from the same file after construction.
    """
    try:
        import onnxruntime as ort

        if not model_path:
            import nudenet

            model_path = os.path.join(os.path.dirname(nudenet.__file__), "320n.onnx")
        detector.onnx_session = ort.InferenceSession(
            model_path, sess_options=session_options(), providers=providers()
        )
    except Exception as exc:
        # The uncapped session NudeDetector built still works; only CPU use suffers.
        logger.warning("Could not cap NudeNet threads: %s", exc)
