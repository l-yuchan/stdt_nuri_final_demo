"""One TOML file selects every hardware implementation.

The pipeline never asks which board is attached: it talks to the interfaces in
:mod:`nuri_device.hardware.base`, and this module decides which classes behind
them get built. Porting to a Raspberry Pi 5 means editing this file, not the
pipeline.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from nuri_mvp import MODEL_DIR

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
CONFIG_ENV: Final[str] = "NURI_DEVICE_CONFIG"


@dataclass(frozen=True, slots=True)
class LedConfig:
    """LED output settings shared by the demo and the prototype."""

    backend: Literal["arduino", "rpi_gpio", "mock"] = "mock"
    serial_port: str = "auto"
    baudrate: int = 115200
    ack_timeout_s: float = 2.0
    primary_state: int = 1
    secondary_state: int = 2
    demo_wiring: Path | None = None
    demo_protocol: Literal["nano18", "v2"] = "nano18"
    rpi_pins: tuple[int, ...] = (
        17,
        27,
        22,
        5,
        6,
        13,
        19,
        26,
        21,
        20,
        16,
        12,
        25,
        24,
        23,
        18,
    )

    def __post_init__(self) -> None:
        """Reject unsupported demo controller protocols at configuration load."""
        if self.demo_protocol not in ("nano18", "v2"):
            raise ValueError(f"unknown demo LED protocol: {self.demo_protocol!r}")


@dataclass(frozen=True, slots=True)
class AudioConfig:
    """Microphone capture and speech-to-text."""

    mic_backend: Literal["sounddevice", "none"] = "none"
    transcriber: Literal["faster_whisper", "whisper_cli", "none"] = "faster_whisper"
    whisper_model: str = "small"
    whisper_cli: str = "whisper-ko"
    language: str = "ko"
    sample_rate: int = 16000
    max_seconds: float = 60.0
    # 장치 이름 일부 또는 인덱스. 비우면 시스템 기본 입력을 쓰되,
    # Voicemeeter 같은 가상 장치를 건너뛰고 실제 마이크를 먼저 고른다.
    input_device: str | int | None = None


@dataclass(frozen=True, slots=True)
class SpeakerConfig:
    """Text-to-speech output."""

    backend: Literal["auto", "sapi", "espeak", "null"] = "auto"
    enabled: bool = True
    # 재생 장치 이름 일부 또는 인덱스. 비우면 sounddevice가 실제 스피커를 고른다.
    output_device: str | int | None = None


@dataclass(frozen=True, slots=True)
class MlConfig:
    """Model locations and the recommendation basis."""

    extractor: Literal["e5", "tfidf"] = "e5"
    model_dir: Path = MODEL_DIR
    basis: Literal["strength", "weakness"] = "strength"
    link_top_k: int = 3


@dataclass(frozen=True, slots=True)
class PrintConfig:
    """Opt into a specific Windows print queue for the demo kiosk."""

    queue: str = ""


@dataclass(frozen=True, slots=True)
class ServerConfig:
    """Local web UI."""

    host: str = "127.0.0.1"
    port: int = 8770


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Everything one run needs to know."""

    root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    runs_dir: Path = PROJECT_ROOT / "runs"
    led: LedConfig = field(default_factory=LedConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    speaker: SpeakerConfig = field(default_factory=SpeakerConfig)
    ml: MlConfig = field(default_factory=MlConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    printing: PrintConfig = field(default_factory=PrintConfig)

    @property
    def demo_exhibits_path(self) -> Path:
        """Path to the full exhibition program catalog for the kiosk."""
        return self.data_dir / "demo_exhibits.json"

    @property
    def demo_wiring_path(self) -> Path:
        """Use the shipped demo wiring unless the boot TOML specifies another map."""
        return self.led.demo_wiring or self.data_dir / "demo_led_wiring.csv"

    @property
    def layout_path(self) -> Path:
        """Path to the schematic floor layout JSON."""
        return self.data_dir / "floor1_layout.json"

    @property
    def personality_path(self) -> Path:
        """Path to the 20-type mapping JSON."""
        return self.data_dir / "personality_exhibits.json"

    @property
    def bank_path(self) -> Path:
        """Path to the indicator bank CSV."""
        return self.data_dir / "indicator_bank.csv"

    @property
    def wiring_path(self) -> Path:
        """Path to the 1F wiring CSV."""
        return self.data_dir / "floor1_leds.csv"


def _section(payload: dict[str, Any], name: str, dataclass_type: type) -> Any:  # noqa: ANN401
    """Build one config dataclass from a TOML table, rejecting unknown keys."""
    values = payload.get(name, {})
    if not isinstance(values, dict):
        message = f"config section [{name}] must be a table"
        raise ValueError(message)
    allowed = set(dataclass_type.__dataclass_fields__)
    unknown = set(values) - allowed
    if unknown:
        message = f"config section [{name}] has unknown keys: {sorted(unknown)}"
        raise ValueError(message)
    return dataclass_type(**values)


def load_config(path: Path | None = None) -> AppConfig:
    """Load the TOML config, or return defaults when no file exists.

    Data paths in the file are resolved against the project root, so the same
    file works from any working directory. ``runs_dir`` isolates local state.
    """
    candidate = path or Path(os.environ.get(CONFIG_ENV, PROJECT_ROOT / "config.toml"))
    if not candidate.exists():
        return AppConfig()
    payload = tomllib.loads(candidate.read_text(encoding="utf-8"))
    root = PROJECT_ROOT
    for section, key in (("led", "demo_wiring"), ("ml", "model_dir")):
        values = payload.get(section)
        if isinstance(values, dict) and key in values:
            values[key] = (root / str(values[key])).resolve()
    return AppConfig(
        root=root,
        data_dir=root / "data",
        runs_dir=(root / payload.get("runs_dir", "runs")).resolve(),
        led=_section(payload, "led", LedConfig),
        audio=_section(payload, "audio", AudioConfig),
        speaker=_section(payload, "speaker", SpeakerConfig),
        ml=_section(payload, "ml", MlConfig),
        server=_section(payload, "server", ServerConfig),
        printing=_section(payload, "printing", PrintConfig),
    )
