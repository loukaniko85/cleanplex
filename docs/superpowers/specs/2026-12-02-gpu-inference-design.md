# GPU inference for NudeNet and SigLIP

## Intent

Add optional CUDA inference acceleration for NudeNet and SigLIP while keeping
the current CPU image as the default. The existing “Hardware video decoding”
setting is ffmpeg decode only; this feature is separate and must be labelled
clearly everywhere.

## Goals

- Detect whether onnxruntime exposes `CUDAExecutionProvider`.
- Use CUDA when the user selects `auto` or `cuda` and the provider is available;
  otherwise fall back to CPU without failing a scan.
- Apply the provider to NudeNet’s rebuilt session and SigLIP’s sessions.
- Ship an amd64 GPU image and a compose overlay; keep the CPU image unchanged.
- Report the active provider in Settings and logs.

## Non-goals

- No GPU acceleration of ffmpeg decoding in this feature; that stays the
  existing `hw_decode` path.
- No ROCm/Metal/DirectML support.
- No auto-install of NVIDIA drivers or toolkit on the host.

## Settings

`inference_device`: `auto` (default), `cpu`, `cuda`.

- `auto`: CUDA if available, else CPU.
- `cuda`: CUDA if available; if not, log a warning and use CPU.
- `cpu`: always CPU.

Add `CLEANPLEX_INFERENCE_DEVICE` as an environment override for container
deployments.

## Implementation

1. `ort_runtime.py`
   - `configure(workers, threads=0, device="auto")` stores the requested device
     and resolves providers once.
   - `providers()` returns `["CUDAExecutionProvider", "CPUExecutionProvider"]`
     when CUDA is available and selected, else `["CPUExecutionProvider"]`.
   - `active_provider()` returns the provider actually chosen for status/UI.
   - `session_options()` unchanged, plus provider options for CUDA only when
     selected (device id, arena strategy).
2. `siglip_detector._session` passes `providers=ort_runtime.providers()`.
3. `scanner.prepare_detectors`/`limit_nudenet_threads` rebuilds NudeNet’s
   session with `providers=ort_runtime.providers()`.
4. `scanner_loop` configures ort with `config.inference_device` and logs
   `Inference provider: cuda` or `cpu`.
5. `config.py`/`database.py` add `inference_device`; Settings → Detection &
   Performance gets a device selector and the active-provider line.
6. “Hardware video decoding” hint becomes “ffmpeg decoding only; AI inference
   uses the device below.”

## GPU image and deployment

- Add `Dockerfile.gpu`, amd64 only, based on
  `nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04` (Python 3.12), installing the
  same runtime packages, then replacing CPU `onnxruntime` with
  `onnxruntime-gpu`.
- `.github/workflows/docker.yml` gets a `gpu` job that publishes
  `ghcr.io/loukaniko85/cleanplex:0.4.0-gpu` and `:gpu`.
- `docker/compose.gpu.yml` overlay sets the GPU image, `inference_device: cuda`,
  and the NVIDIA device reservation.
- README documents the NVIDIA Container Toolkit requirement and that the host
  driver must support the container CUDA version.

## Verification

- Unit tests with a fake onnxruntime: `auto` chooses CUDA when available,
  `cuda` falls back with a warning, `cpu` never returns CUDA.
- SigLIP session call receives the selected providers.
- NudeNet session rebuild receives the selected providers.
- CPU image still builds and scans; GPU image builds in CI and `ffmpeg
  -hwaccels`/`python -c "import onnxruntime..."` report CUDA.
- Settings shows the active provider and a scan log records it.
