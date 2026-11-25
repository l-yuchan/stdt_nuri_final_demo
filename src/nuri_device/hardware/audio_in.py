"""Microphone capture and Korean speech-to-text.

Recording uses ``sounddevice`` (PortAudio), which is the same call on Windows
and on a Raspberry Pi. Transcription defaults to ``faster-whisper`` running on
CPU; ``whisper-ko`` wraps the same idea around the local whisper.cpp build.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import wave
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nuri_device.hardware.base import HardwareError


class SoundDeviceMicrophone:
    """Collect mono 16-bit frames until :meth:`stop` writes a WAV file."""

    def __init__(
        self,
        output_dir: Path,
        *,
        sample_rate: int = 16000,
        max_seconds: float = 60.0,
        device: str | int | None = None,
    ) -> None:
        self._output_dir = output_dir
        self._sample_rate = sample_rate
        self._max_seconds = max_seconds
        self._device_request = device
        self._device: str | int | None = None
        self._frames: list[Any] = []
        self._stream: Any = None
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        device = self._device if self._device is not None else self._device_request
        return f"sounddevice:{device}" if device is not None else "sounddevice"

    def start(self) -> None:
        if self._stream is not None:
            message = "recording already started"
            raise HardwareError(message)
        try:
            import numpy as np
            import sounddevice
        except ImportError as error:
            raise HardwareError(f"sounddevice/numpy missing: {error}") from error
        self._frames = []
        self._np = np
        self._device = _resolve_input_index(
            sounddevice, _pick_input_device(sounddevice, self._device_request)
        )

        def callback(  # PortAudio hands over numpy arrays
            indata: Any, _frames: int, _time: Any, status: Any  # noqa: ANN401
        ) -> None:
            del status
            with self._lock:
                if len(self._frames) * 1024 <= self._max_seconds * self._sample_rate:
                    self._frames.append(indata.copy())

        try:
            self._stream = sounddevice.InputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
                device=self._device,
                callback=callback,
            )
            self._stream.start()
        except Exception as error:  # PortAudio raises its own error types
            self._stream = None
            raise HardwareError(f"cannot open microphone: {error}") from error

    def stop(self) -> Path:
        if self._stream is None:
            message = "recording was not started"
            raise HardwareError(message)
        self._stream.stop()
        self._stream.close()
        self._stream = None
        with self._lock:
            chunks = list(self._frames)
            self._frames = []
        if not chunks:
            message = "microphone captured no audio"
            raise HardwareError(message)
        samples = self._np.concatenate(chunks, axis=0)
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
        path = self._output_dir / f"speech-{stamp}.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(self._sample_rate)
            handle.writeframes(samples.tobytes())
        return path


class FasterWhisperTranscriber:
    """Transcribe with faster-whisper on CPU (int8)."""

    def __init__(self, model: str = "small", language: str = "ko") -> None:
        self._model_name = model
        self._language = language
        self._model: Any = None

    @property
    def name(self) -> str:
        return f"faster-whisper:{self._model_name}"

    def _load(self) -> Any:  # noqa: ANN401 - faster-whisper's model type
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as error:
                raise HardwareError(f"faster-whisper missing: {error}") from error
            self._model = WhisperModel(self._model_name, device="cpu", compute_type="int8")
        return self._model

    def transcribe(self, wav_path: Path) -> str:
        model = self._load()
        audio = _read_pcm16(wav_path)
        source = str(wav_path) if audio is None else audio
        try:
            segments, _info = model.transcribe(
                source, language=self._language, beam_size=5, vad_filter=True
            )
            text = " ".join(segment.text.strip() for segment in segments)
        except Exception as error:
            raise HardwareError(f"transcription failed: {error}") from error
        text = " ".join(text.split())
        if not text:
            message = "transcript is empty"
            raise HardwareError(message)
        return text


class WhisperCliTranscriber:
    """Transcribe by shelling out to a whisper.cpp wrapper such as ``whisper-ko``."""

    def __init__(self, command: str = "whisper-ko") -> None:
        self._command = command

    @property
    def name(self) -> str:
        return f"cli:{self._command}"

    def transcribe(self, wav_path: Path) -> str:
        args = [self._command, "-f", str(wav_path), "-np", "-nt"]
        if sys.platform == "win32":
            # .cmd wrappers are not executables; cmd.exe has to resolve them.
            args = ["cmd", "/c", *args]
        try:
            result = subprocess.run(  # noqa: S603
                args,
                capture_output=True,
                check=False,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as error:
            raise HardwareError(f"{self._command} not found: {error}") from error
        text = " ".join(result.stdout.split())
        if result.returncode != 0 or not text:
            message = f"{self._command} failed ({result.returncode}): {result.stderr[-300:]}"
            raise HardwareError(message)
        return text


VIRTUAL_MIC_HINTS = ("voicemeeter", "virtual", "vb-audio", "매퍼", "mapper")
REAL_MIC_HINTS = ("microphone", "마이크")


def _pick_input_device(sounddevice: Any, requested: str | int | None) -> str | int | None:  # noqa: ANN401
    """Resolve the capture device.

    Returns a device *name*, not an index: PortAudio re-enumerates host APIs
    between queries, so index 9 in one listing is a different endpoint in the
    next. An explicit request always wins; otherwise prefer a real microphone
    and skip virtual cables (Voicemeeter) and mapper devices.
    """
    if requested is not None:
        return requested
    try:
        devices = sounddevice.query_devices()
    except Exception:
        return None
    candidates: list[tuple[str, str]] = []
    for device in devices:
        if device["max_input_channels"] < 1:
            continue
        name = str(device["name"])
        lowered = name.lower()
        if any(hint in lowered for hint in VIRTUAL_MIC_HINTS):
            continue
        candidates.append((name, lowered))
    for name, lowered in candidates:
        if any(hint in lowered for hint in REAL_MIC_HINTS):
            return name
    return candidates[0][0] if candidates else None


def _resolve_input_index(sounddevice: Any, target: Any) -> Any:  # noqa: ANN401
    """Turn an input device name into a current index (see audio_out)."""
    if not isinstance(target, str):
        return target
    try:
        devices = sounddevice.query_devices()
    except Exception:
        return target
    for index, device in enumerate(devices):
        if device["max_input_channels"] < 1:
            continue
        if str(device["name"]) == target:
            return index
    return target


class NullTranscriber:
    """Placeholder used when speech input is disabled."""

    @property
    def name(self) -> str:
        return "none"

    def transcribe(self, wav_path: Path) -> str:
        del wav_path
        message = "speech-to-text is disabled"
        raise HardwareError(message)


def _read_pcm16(wav_path: Path) -> Any:  # noqa: ANN401 - numpy array or None
    """Decode our own 16 kHz mono PCM16 WAV in-process.

    faster-whisper would otherwise hand the file to PyAV, whose ``av.open``
    keyword arguments moved between PyAV majors; the recorder always writes
    this exact format, so reading it with the stdlib is both faster and one
    less version to pin. Other formats fall back to the file path.
    """
    try:
        import numpy as np
    except ImportError:
        return None
    with wave.open(str(wav_path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            return None
        if handle.getframerate() != 16000:
            return None
        frames = handle.readframes(handle.getnframes())
    if not frames:
        return None
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
    return samples / 32768.0
