"""Config decides the hardware; a typo must fail at start, not at demo time."""

from __future__ import annotations

from pathlib import Path

import pytest

from nuri_device.config import PROJECT_ROOT, load_config


def test_example_config_selects_the_laptop_stack() -> None:
    config = load_config(PROJECT_ROOT / "config.example.toml")
    assert config.led.backend == "arduino"
    assert config.audio.mic_backend == "sounddevice"
    assert config.ml.extractor == "e5"
    assert config.ml.model_dir.is_absolute()
    assert config.server.port == 8770


def test_missing_config_falls_back_to_safe_defaults(tmp_path: Path) -> None:
    config = load_config(tmp_path / "absent.toml")
    assert config.led.backend == "mock"
    assert config.audio.mic_backend == "none"
    assert config.speaker.enabled is True


def test_unknown_key_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "bad.toml"
    path.write_text('[led]\nbackend = "mock"\nserail_port = "COM3"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown keys"):
        load_config(path)


def test_paths_resolve_against_project_root(tmp_path: Path) -> None:
    path = tmp_path / "cfg.toml"
    path.write_text(
        'runs_dir = "runs/test"\n[ml]\nmodel_dir = "local/model"\n'
        '[led]\ndemo_wiring = "runs/wiring.csv"\n',
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.runs_dir == PROJECT_ROOT / "runs" / "test"
    assert config.ml.model_dir == PROJECT_ROOT / "local" / "model"
    assert config.led.demo_wiring == PROJECT_ROOT / "runs" / "wiring.csv"


def test_rehearsal_config_uses_separate_local_state() -> None:
    config = load_config(PROJECT_ROOT / "config.rehearsal.toml")
    assert config.runs_dir == PROJECT_ROOT / "runs" / "rehearsal"
    assert config.led.backend == "mock"
    assert config.audio.transcriber == "none"
    assert config.speaker.enabled is False
