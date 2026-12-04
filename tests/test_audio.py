"""Audio plumbing that must not depend on a device being present."""

from __future__ import annotations

import math
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nuri_device.hardware import audio_in, audio_out
from nuri_device.hardware.audio_in import (
    SoundDeviceMicrophone,
    WhisperCliTranscriber,
    _input_settings,
    _read_pcm16,
)
from nuri_device.hardware.audio_out import SapiSpeaker, pick_output_device
from nuri_device.hardware.base import HardwareError


class FakeSoundDevice:
    def __init__(self, devices: list[dict[str, object]]) -> None:
        self._devices = devices

    def query_devices(self, device=None, *, kind=None):
        if device is None:
            return self._devices
        if isinstance(device, int):
            return self._devices[device]
        return next(item for item in self._devices if item["name"] == device)

    def query_hostapis(self):
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]


def _device(name: str, channels: int, *, hostapi: int = 0) -> dict[str, object]:
    return {
        "name": name,
        "max_input_channels": channels,
        "max_output_channels": 0,
        "hostapi": hostapi,
        "default_samplerate": 48000,
    }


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
    assert _input_settings(fake, None, 16000) == (2, 16000)


def test_explicit_device_wins() -> None:
    fake = FakeSoundDevice([_device("Microphone Array (Intel)", 4), _device("USB Mic", 1)])
    assert _input_settings(fake, 1, 16000) == (1, 16000)
    assert _input_settings(fake, "USB Mic", 16000) == ("USB Mic", 16000)


def test_no_physical_input_does_not_open_a_virtual_default() -> None:
    device = FakeSoundDevice([_device("Speaker", 0), _device("Voicemeeter Out B1", 8)])
    with pytest.raises(HardwareError, match="no physical microphone"):
        _input_settings(device, None, 16000)


def test_real_microphone_prefers_wasapi_and_uses_its_native_rate() -> None:
    devices = FakeSoundDevice(
        [
            _device("Microphone Array", 4),
            _device("Microphone Array", 2, hostapi=1),
            _device("Voicemeeter Out B1", 8, hostapi=1),
        ]
    )
    assert _input_settings(devices, None, 16000) == (1, 48000)
    assert _input_settings(devices, 0, 16000) == (0, 16000)


def test_pcm16_wav_is_decoded_to_float_range(tmp_path: Path) -> None:
    path = tmp_path / "tone.wav"
    samples = [int(20000 * math.sin(2 * math.pi * 440 * index / 16000)) for index in range(1600)]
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


def test_native_mono_capture_resamples_to_whisper_input(tmp_path: Path) -> None:
    path = tmp_path / "native.wav"
    rate = 48000
    times = np.arange(rate // 10) / rate
    samples = (16000 * np.sin(2 * math.pi * 440 * times)).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())
    decoded = _read_pcm16(path)
    assert decoded.shape == (1600,)
    reference = np.sin(2 * math.pi * 440 * np.arange(1600) / 16000)
    assert np.corrcoef(reference, decoded)[0, 1] > 0.999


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


@pytest.mark.parametrize("failure", [False, True])
def test_transient_sapi_audio_is_removed_after_playback(monkeypatch, failure):
    played = []

    def synthesize(path, text, _voice):
        path.write_text(text, encoding="utf-8")

    def play(path, device):
        assert path.read_text(encoding="utf-8") == "안내"
        assert device == "내장 스피커"
        played.append(path)
        if failure:
            raise HardwareError("speaker disconnected")

    monkeypatch.setattr(audio_out, "_write_sapi_wav", synthesize)
    monkeypatch.setattr(audio_out, "_play_wav", play)
    speaker = SapiSpeaker(None, device="내장 스피커")
    if failure:
        with pytest.raises(HardwareError, match="speaker disconnected"):
            speaker.speak("안내")
    else:
        speaker.speak("안내")

    assert played and not played[0].exists()


def test_whisper_cli_times_out_and_releases_the_windows_wrapper(tmp_path, monkeypatch):
    class Wrapper:
        pid = 222
        child_alive = True

        def __enter__(self):
            return self

        def __exit__(self, *_error):
            assert not self.child_alive

        def communicate(self, timeout):
            assert 0 < timeout < 120
            raise subprocess.TimeoutExpired("whisper-ko", timeout)

        def kill(self):
            assert not self.child_alive, "killing cmd alone leaves the whisper child running"

    wrapper = Wrapper()

    def taskkill(args, *, timeout, **_kwargs):
        if "/T" in args and args[args.index("/PID") + 1] == str(wrapper.pid):
            assert 0 < timeout < 10
            wrapper.child_alive = False

    monkeypatch.setattr(audio_in, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(subprocess, "Popen", lambda *_args, **_kwargs: wrapper)
    monkeypatch.setattr(subprocess, "run", taskkill)
    with pytest.raises(HardwareError, match="timed out"):
        WhisperCliTranscriber().transcribe(tmp_path / "sample.wav")
