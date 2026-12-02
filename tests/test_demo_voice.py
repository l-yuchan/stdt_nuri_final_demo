"""Voice routes with real PCM handling and controlled devices and deadlines."""

from __future__ import annotations

import sys
import wave
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nuri_device.config import AppConfig, AudioConfig
from nuri_device.hardware.audio_in import CapturedAudio
from nuri_device.server import demo_voice
from nuri_device.server.demo_voice import DemoVoice


class _Stream:
    def __init__(self, callback, *, fail_start=False):
        self.callback = callback
        self.fail_start = fail_start
        self.fail_stop = False
        self.closed = False
        self.active = False

    def start(self):
        if self.fail_start:
            raise OSError("device unavailable")
        self.active = True

    def stop(self):
        if self.fail_stop:
            raise OSError("device disconnected")
        self.active = False

    def abort(self):
        self.active = False

    def close(self):
        self.closed = True
        self.active = False

    def feed(self, samples):
        self.callback(samples[:, None], len(samples), None, None)


class _Device:
    def __init__(self):
        self.streams = []
        self.fail_start = False

    def query_hostapis(self):
        return [{"name": "Recorder"}]

    def query_devices(self, _device, *, kind):
        assert kind == "input"
        return {"hostapi": 0}

    def InputStream(self, *, callback, **_settings):
        assert not any(stream.active for stream in self.streams)
        stream = _Stream(callback, fail_start=self.fail_start)
        self.streams.append(stream)
        return stream


class _Transcriber:
    def __init__(self):
        self.samples = []
        self.answer = "  아이가 그림을 그렸어요.  "

    def transcribe(self, wav_path):
        with wave.open(str(wav_path), "rb") as wav:
            assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 16000)
            self.samples.append(wav.readframes(wav.getnframes()))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class _ManualTimer:
    def __init__(self, interval, target, args):
        self.interval = interval
        self.target = target
        self.args = args
        self.armed = False
        self.daemon = False

    def start(self):
        self.armed = True

    def cancel(self):
        self.armed = False

    def fire(self, *, raced=False):
        if self.armed or raced:
            self.armed = False
            self.target(*self.args)


@dataclass
class _Rig:
    voice: DemoVoice
    client: TestClient
    device: _Device
    stt: _Transcriber
    timers: list[_ManualTimer]
    temp_dirs: list[Path]
    runs_dir: Path

    @property
    def stream(self):
        return self.device.streams[-1]

    def post(self, action, recording_id=None):
        url = f"/api/demo/voice/{action}"
        if recording_id is None:
            return self.client.post(url)
        return self.client.post(url, json={"recording_id": recording_id})

    def start(self):
        response = self.post("start")
        assert response.status_code == 200
        return response.json()["recording_id"]

    def assert_clean(self):
        assert not any(path.exists() for path in self.temp_dirs)
        assert not self.runs_dir.exists()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    device, stt, timers, temp_dirs = _Device(), _Transcriber(), [], []

    def create_temp_directory(**kwargs):
        directory = TemporaryDirectory(dir=tmp_path, **kwargs)
        temp_dirs.append(Path(directory.name))
        return directory

    def create_timer(interval, target, args):
        timer = _ManualTimer(interval, target, args)
        timers.append(timer)
        return timer

    monkeypatch.setitem(sys.modules, "sounddevice", device)
    monkeypatch.setattr(
        demo_voice, "find_spec", {"sounddevice": object(), "faster_whisper": object()}.get
    )
    monkeypatch.setattr(demo_voice, "build_transcriber", lambda _config: stt)
    monkeypatch.setattr(demo_voice, "TemporaryDirectory", create_temp_directory)
    monkeypatch.setattr(demo_voice, "Timer", create_timer)
    runs_dir = tmp_path / "runs"
    voice = DemoVoice(
        AppConfig(
            runs_dir=runs_dir,
            audio=AudioConfig(mic_backend="sounddevice", input_device=0, max_seconds=0.1),
        )
    )
    app = FastAPI()
    app.include_router(voice.router)
    with TestClient(app) as client:
        try:
            yield _Rig(voice, client, device, stt, timers, temp_dirs, runs_dir)
        finally:
            voice.close()


@pytest.mark.parametrize(
    ("mic_backend", "transcriber", "modules", "cli_path", "available"),
    [
        pytest.param(
            "none", "faster_whisper", ("sounddevice", "faster_whisper"), None, False, id="keyboard"
        ),
        pytest.param(
            "sounddevice", "none", ("sounddevice", "faster_whisper"), None, False, id="no-stt"
        ),
        pytest.param(
            "sounddevice", "unknown", ("sounddevice", "faster_whisper"), None, False, id="bad-stt"
        ),
        pytest.param(
            "sounddevice", "faster_whisper", ("faster_whisper",), None, False, id="missing-mic"
        ),
        pytest.param(
            "sounddevice", "faster_whisper", ("sounddevice",), None, False, id="missing-whisper"
        ),
        pytest.param("sounddevice", "whisper_cli", ("sounddevice",), None, False, id="missing-cli"),
        pytest.param(
            "sounddevice", "whisper_cli", ("sounddevice",), "bin/speech.cmd", True, id="windows-cli"
        ),
    ],
)
def test_voice_start_requires_configured_backend(
    tmp_path, monkeypatch, mic_backend, transcriber, modules, cli_path, available
):
    device = _Device()
    monkeypatch.setitem(sys.modules, "sounddevice", device)
    monkeypatch.setattr(demo_voice, "find_spec", dict.fromkeys(modules, object()).get)
    monkeypatch.setattr(demo_voice, "which", {"speech.cmd": cli_path}.get)
    voice = DemoVoice(
        AppConfig(
            runs_dir=tmp_path / "runs",
            audio=AudioConfig(
                mic_backend=mic_backend,
                transcriber=transcriber,
                whisper_cli="speech.cmd",
                input_device=0,
            ),
        )
    )
    app = FastAPI()
    app.include_router(voice.router)
    with TestClient(app) as client:
        try:
            assert voice.available is available
            assert not device.streams
            result = client.post("/api/demo/voice/start")
            if available:
                assert result.status_code == 200
                assert device.streams
            else:
                assert result.status_code == 503
                assert "키보드" in result.json()["detail"]
                assert not device.streams
        finally:
            voice.close()


def _voice_samples(amplitude=2000, length=1600):
    return np.resize(np.array([amplitude, -amplitude], dtype=np.int16), length)


def test_stop_transcribes_only_bounded_actual_frames_and_deletes_wav(rig):
    assert not rig.device.streams
    recording = rig.start()
    samples = _voice_samples(length=2400)
    cuts = (0, 73, 480, 497, 2300, 2400)
    for first, last in pairwise(cuts):
        rig.stream.feed(samples[first:last])
    result = rig.post("stop", recording)
    assert result.status_code == 200
    assert result.json() == {"text": "아이가 그림을 그렸어요."}
    assert result.headers["cache-control"] == "no-store"
    assert rig.stream.closed
    assert rig.stt.samples == [samples[:1600].tobytes()]
    assert len(rig.temp_dirs) == 1
    rig.assert_clean()


@pytest.mark.parametrize("quiet", ["no frames", "quiet background", "one click", "too short"])
def test_no_inference_for_no_audio_or_near_silence(rig, quiet):
    recording = rig.start()
    if quiet == "quiet background":
        rig.stream.feed(_voice_samples(amplitude=30) + 800)
    elif quiet == "one click":
        samples = np.zeros(1600, dtype=np.int16)
        samples[600] = 30000
        rig.stream.feed(samples)
    elif quiet == "too short":
        rig.stream.feed(_voice_samples(length=320))
    result = rig.post("stop", recording)
    assert result.status_code == 422
    assert "키보드" in result.json()["detail"]
    assert rig.stream.closed
    assert not rig.stt.samples and not rig.temp_dirs
    rig.post("cancel", rig.start()).raise_for_status()


def test_cancel_and_stale_ids_cannot_consume_the_next_recording(rig):
    first = rig.start()
    previous_stream = rig.stream
    previous_stream.feed(_voice_samples(5000, length=1200))
    assert rig.post("start").status_code == 409
    canceled = rig.post("cancel", first)
    assert canceled.status_code == 204 and canceled.content == b""
    assert previous_stream.closed
    assert not rig.stt.samples and not rig.temp_dirs

    second = rig.start()
    assert second != first
    rig.timers[0].fire(raced=True)
    assert rig.post("stop", first).status_code == 409
    assert rig.post("cancel", first).status_code == 409
    assert rig.stream.active
    previous_stream.feed(_voice_samples(9000))
    samples = _voice_samples()
    rig.stream.feed(samples)
    assert rig.post("stop", second).status_code == 200
    assert rig.stt.samples == [samples.tobytes()]
    rig.assert_clean()


def test_bounded_take_available_until_grace_deadline_then_discarded(rig):
    first = rig.start()
    first_samples = _voice_samples(5000)
    rig.stream.feed(first_samples)
    assert rig.timers[0].interval == rig.voice.max_seconds
    rig.timers[0].fire()
    assert rig.stream.closed
    assert not rig.stt.samples and not rig.temp_dirs
    assert rig.post("stop", first).status_code == 200
    assert rig.stt.samples == [first_samples.tobytes()]

    second = rig.start()
    rig.stream.feed(_voice_samples(6000))
    rig.timers[-1].fire()
    assert rig.stream.closed
    rig.timers[-1].fire()
    third = rig.start()
    assert rig.post("stop", second).status_code == 409
    rig.post("cancel", third).raise_for_status()
    assert len(rig.temp_dirs) == 1
    rig.assert_clean()


def test_stream_released_on_start_and_stop_errors_and_close(rig):
    rig.device.fail_start = True
    result = rig.post("start")
    assert result.status_code == 503
    assert "마이크" in result.json()["detail"]
    assert rig.stream.closed

    rig.device.fail_start = False
    recording = rig.start()
    rig.stream.feed(_voice_samples())
    rig.stream.fail_stop = True
    assert rig.post("stop", recording).status_code == 503
    assert rig.stream.closed

    rig.start()
    rig.stream.feed(_voice_samples())
    rig.voice.close()
    assert rig.stream.closed
    assert rig.post("start").status_code == 503
    assert not rig.stt.samples and not rig.temp_dirs


@pytest.mark.parametrize(
    ("answer", "status"), [(" \n ", 422), (RuntimeError("private speech diagnostic"), 503)]
)
def test_transcriber_failure_deletes_wav_and_allows_retry(rig, answer, status):
    rig.stt.answer = answer
    recording = rig.start()
    rig.stream.feed(_voice_samples())
    result = rig.post("stop", recording)
    assert result.status_code == status
    assert "키보드" in result.json()["detail"]
    assert "private speech diagnostic" not in result.text
    assert len(rig.stt.samples) == 1
    rig.assert_clean()

    rig.stt.answer = "다시 녹음했어요."
    recording = rig.start()
    rig.stream.feed(_voice_samples())
    assert rig.post("stop", recording).json() == {"text": "다시 녹음했어요."}
    rig.assert_clean()


def test_partial_wav_write_is_cleaned_up_without_inference(rig, monkeypatch):
    def fail_write(_audio, path):
        path.write_bytes(b"RIFF")
        raise OSError("write interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(CapturedAudio, "write_wav", fail_write)
        recording = rig.start()
        rig.stream.feed(_voice_samples())
        assert rig.post("stop", recording).status_code == 503
    assert rig.stream.closed
    assert not rig.stt.samples
    assert len(rig.temp_dirs) == 1
    rig.assert_clean()
    rig.post("cancel", rig.start()).raise_for_status()
