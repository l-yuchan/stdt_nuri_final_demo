"""Shared fixtures: a laptop-free config and a pipeline built from it."""

from __future__ import annotations

from pathlib import Path

import pytest

from nuri_device.config import (
    PROJECT_ROOT,
    AppConfig,
    AudioConfig,
    LedConfig,
    MlConfig,
    ServerConfig,
    SpeakerConfig,
)
from nuri_device.pipeline import Pipeline

DATA_DIR = PROJECT_ROOT / "data"
MODEL_DIR = PROJECT_ROOT.parent / "nuri-mvp" / "models"


@pytest.fixture
def config(tmp_path: Path) -> AppConfig:
    """A config with no devices: mock LEDs, no microphone, silent speaker."""
    return AppConfig(
        runs_dir=tmp_path / "runs",
        data_dir=DATA_DIR,
        led=LedConfig(backend="mock"),
        audio=AudioConfig(mic_backend="none", transcriber="none"),
        speaker=SpeakerConfig(backend="null", enabled=False),
        ml=MlConfig(extractor="tfidf", model_dir=MODEL_DIR),
        server=ServerConfig(port=0),
    )


@pytest.fixture(scope="session")
def session_pipeline(tmp_path_factory: pytest.TempPathFactory) -> Pipeline:
    """One real pipeline reused by read-only tests (model load is expensive)."""
    runs = tmp_path_factory.mktemp("runs")
    settings = AppConfig(
        runs_dir=runs,
        data_dir=DATA_DIR,
        led=LedConfig(backend="mock"),
        audio=AudioConfig(mic_backend="none", transcriber="none"),
        speaker=SpeakerConfig(backend="null", enabled=False),
        ml=MlConfig(extractor="tfidf", model_dir=MODEL_DIR),
        server=ServerConfig(port=0),
    )
    return Pipeline.build(settings)
