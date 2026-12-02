"""GPU provider selection with a CPU fallback."""

from __future__ import annotations

import sys
import types

from cleanplex import ort_runtime


def _fake_ort(available):
    fake = types.SimpleNamespace()
    fake.get_available_providers = lambda: list(available)
    return fake


def test_auto_uses_cuda_when_available(monkeypatch):
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(
        ["CUDAExecutionProvider", "CPUExecutionProvider"]
    ))
    ort_runtime.configure(1, device="auto")
    assert ort_runtime.active_provider() == "cuda"
    assert ort_runtime.providers()[0] == "CUDAExecutionProvider"


def test_cuda_falls_back_to_cpu(monkeypatch):
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(["CPUExecutionProvider"]))
    ort_runtime.configure(1, device="cuda")
    assert ort_runtime.active_provider() == "cpu"
    assert ort_runtime.providers() == ["CPUExecutionProvider"]


def test_cpu_never_uses_cuda(monkeypatch):
    monkeypatch.setitem(sys.modules, "onnxruntime", _fake_ort(
        ["CUDAExecutionProvider", "CPUExecutionProvider"]
    ))
    ort_runtime.configure(1, device="cpu")
    assert ort_runtime.active_provider() == "cpu"
    assert ort_runtime.providers() == ["CPUExecutionProvider"]


def test_nudenet_session_gets_selected_providers(monkeypatch):
    captured = {}

    class FakeOptions:
        intra_op_num_threads = 0
        inter_op_num_threads = 0
        def add_session_config_entry(self, *_args):
            return None

    class FakeSession:
        def __init__(self, path, sess_options=None, providers=None):
            captured["path"] = path
            captured["providers"] = providers

    fake = types.SimpleNamespace(
        get_available_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"],
        SessionOptions=FakeOptions, InferenceSession=FakeSession,
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake)
    ort_runtime.configure(1, device="auto")
    detector = types.SimpleNamespace(onnx_session=None)
    ort_runtime.limit_nudenet_threads(detector, "/tmp/model.onnx")
    assert captured["providers"] == ["CUDAExecutionProvider", "CPUExecutionProvider"]
