"""Audio plumbing that must not depend on a device being present."""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

from nuri_device.hardware.audio_in import SoundDeviceMicrophone, _pick_input_device, _read_pcm16
from nuri_device.hardware.audio_out import pick_output_device


class FakeSoundDevice:
    def __init__(self, devices: list[dict[str, object]]) -> None:
        self._devices = devices

    def query_devices(self) -> list[dict[str, object]]:
        return self._devices


def _device(name: str, channels: int) -> dict[str, object]:
    return {"name": name, "max_input_channels": channels, "max_output_channels": 0}


def _output(name: str, channels: int) -> dict[str, object]:
    return {"name": name, "max_input_channels": 0, "max_output_channels": channels}


def test_virtual_cable_is_skipped_for_a_real_microphone() -> None:
    fake = FakeSoundDevice(
        [
            _device("Voicemeeter Out B1", 8),
            _device("Microsoft 사운드 매퍼 - Input", 2),
            _device("Microphone Array (Intel)", 4),
        ]
    )
    assert _pick_input_device(fake, None) == "Microphone Array (Intel)"


def test_explicit_device_wins() -> None:
    fake = FakeSoundDevice([_device("Microphone Array (Intel)", 4)])
    assert _pick_input_device(fake, 7) == 7
    assert _pick_input_device(fake, "USB Mic") == "USB Mic"


def test_no_input_device_returns_none() -> None:
    assert _pick_input_device(FakeSoundDevice([_device("Speaker", 0)]), None) is None


def test_pcm16_wav_is_decoded_to_float_range(tmp_path: Path) -> None:
    path = tmp_path / "tone.wav"
    samples = [
        int(20000 * math.sin(2 * math.pi * 440 * index / 16000)) for index in range(1600)
    ]
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(np.array(samples, dtype=np.int16).tobytes())
    decoded = _read_pcm16(path)
    assert decoded is not None
    assert decoded.dtype == np.float32
    assert len(decoded) == 1600
    assert float(np.abs(decoded).max()) <= 1.0
    assert float(np.abs(decoded).max()) > 0.5
    assert float(np.sqrt((decoded.astype(np.float64) ** 2).mean())) > 0.1


def test_other_wav_formats_fall_back_to_the_path(tmp_path: Path) -> None:
    path = tmp_path / "stereo.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(b"\x00\x00\x00\x00" * 100)
    assert _read_pcm16(path) is None


def test_microphone_name_reports_the_selected_device(tmp_path: Path) -> None:
    microphone = SoundDeviceMicrophone(tmp_path, device="USB Mic")
    assert microphone.name == "sounddevice:USB Mic"


def test_display_audio_is_skipped_for_real_speakers() -> None:
    fake = FakeSoundDevice(
        [
            _output("AAA(HD Audio Driver for Display Audio)", 2),
            _output("Voicemeeter Input", 8),
            _output("\uc2a4\ud53c\ucee4(Realtek(R) Audio)", 2),
        ]
    )
    assert pick_output_device(fake, None) == "\uc2a4\ud53c\ucee4(Realtek(R) Audio)"


def test_explicit_output_device_wins() -> None:
    fake = FakeSoundDevice([_output("\uc2a4\ud53c\ucee4(Realtek(R) Audio)", 2)])
    assert pick_output_device(fake, 5) == 5
