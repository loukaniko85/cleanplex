"""Durable data paths must not depend on HOME inside the container."""

from __future__ import annotations

from cleanplex import paths


def test_data_dir_uses_cleanplex_data(monkeypatch, tmp_path):
    monkeypatch.setenv("CLEANPLEX_DATA", str(tmp_path))
    assert paths.data_dir() == tmp_path
    assert paths.data_path("models", "siglip") == tmp_path / "models" / "siglip"


def test_data_dir_falls_back_to_home(monkeypatch, tmp_path):
    monkeypatch.delenv("CLEANPLEX_DATA", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert paths.data_dir() == tmp_path / ".cleanplex"
