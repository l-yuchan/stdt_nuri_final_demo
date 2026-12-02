"""Microphone capture and Korean speech-to-text.

Recording uses ``sounddevice`` (PortAudio), which is the same call on Windows
and on a Raspberry Pi. Transcription defaults to ``faster-whisper`` running on
CPU; ``whisper-ko`` wraps the same idea around the local whisper.cpp build.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import wave
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from math import gcd
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nuri_device.hardware.base import HardwareError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray


@dataclass(slots=True)
class CapturedAudio:
    """PCM frames detached from a closed microphone stream."""

    sample_rate: int
    chunks: list[NDArray[np.int16]]

    def has_speech(self) -> bool:
        """Screen out quiet audio and brief clicks before asking Whisper."""
        import numpy as np

        # Require three 20 ms windows above ~-46 dBFS; std excludes DC offset.
        window_size = max(1, self.sample_rate // 50)
        window = None
        filled = voiced = 0
        for chunk in self.chunks:
            while len(chunk):
                if not filled and len(chunk) >= window_size:
                    candidate, chunk = chunk[:window_size], chunk[window_size:]
                else:
                    if window is None:
                        window = np.empty(window_size, dtype=np.int16)
                    count = min(window_size - filled, len(chunk))
                    window[filled : filled + count] = chunk[:count]
                    filled += count
                    chunk = chunk[count:]
                    if filled != window_size:
                        continue
                    candidate, filled = window, 0
                if candidate.std() >= 160:
                    voiced += 1
                    if voiced == 3:
                        return True
        return False

    def write_wav(self, path: Path) -> None:
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(self.sample_rate)
            for chunk in self.chunks:
                handle.writeframesraw(memoryview(chunk))


class SoundDeviceMicrophone:
    """Collect bounded mono 16-bit frames with an optional legacy WAV output."""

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
        self._capture_rate = sample_rate
        self._frames: list[NDArray[np.int16]] = []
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
            import sounddevice
        except (ImportError, OSError) as error:
            raise HardwareError(f"sounddevice unavailable: {error}") from error
        try:
            self._device, self._capture_rate = _input_settings(
                sounddevice, self._device_request, self._sample_rate
            )
        except sounddevice.PortAudioError as error:
            raise HardwareError(f"cannot select microphone: {error}") from error
        chunks: list[NDArray[np.int16]] = []
        self._frames = chunks
        frame_limit = int(self._max_seconds * self._capture_rate)
        frame_count = 0

        def callback(  # PortAudio hands over NumPy arrays
            indata: NDArray[np.int16],
            frames: int,
            _time: object,
            _status: object,
        ) -> None:
            nonlocal frame_count
            with self._lock:
                count = min(frames, frame_limit - frame_count)
                if count > 0 and self._frames is chunks:
                    chunks.append(indata[:count, 0].copy())
                    frame_count += count

        stream = None
        try:
            stream = sounddevice.InputStream(
                samplerate=self._capture_rate,
                channels=1,
                dtype="int16",
                device=self._device,
                callback=callback,
            )
            stream.start()
        except Exception as error:  # PortAudio raises its own error types
            with self._lock:
                self._frames = []
                chunks.clear()
            if stream is not None:
                with suppress(Exception):
                    stream.close()
            raise HardwareError(f"cannot open microphone: {error}") from error
        self._stream = stream

    def _finish(self, *, keep_audio: bool) -> list[NDArray[np.int16]]:
        stream, self._stream = self._stream, None
        if stream is None:
            raise HardwareError("recording was not started")
        with self._lock:
            chunks, self._frames = self._frames, []
        if not keep_audio:
            chunks.clear()
        try:
            try:
                if keep_audio:
                    stream.stop()
                else:
                    stream.abort()
            finally:
                stream.close()
        except Exception as error:  # PortAudio raises its own error types
            chunks.clear()
            raise HardwareError(f"cannot close microphone: {error}") from error
        return chunks

    def stop_capture(self) -> CapturedAudio:
        """Close the microphone and return PCM data, without writing to disk."""
        return CapturedAudio(self._capture_rate, self._finish(keep_audio=True))

    def cancel(self) -> None:
        """Close the microphone and discard any pending audio."""
        if self._stream is not None:
            self._finish(keep_audio=False)

    def stop(self) -> Path:
        audio = self.stop_capture()
        if not audio.chunks:
            message = "microphone captured no audio"
            raise HardwareError(message)
        # The prototype keeps its original WAV output in the runs directory.
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
        path = self._output_dir / f"speech-{stamp}.wav"
        audio.write_wav(path)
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

    _TIMEOUT_SECONDS = 90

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
            with subprocess.Popen(  # noqa: S603
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=sys.platform != "win32",
            ) as process:
                try:
                    stdout, stderr = process.communicate(timeout=self._TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired as error:
                    _kill_transcription(process)
                    raise HardwareError(f"{self._command} timed out") from error
        except FileNotFoundError as error:
            raise HardwareError(f"{self._command} not found: {error}") from error
        text = " ".join(stdout.split())
        if process.returncode != 0 or not text:
            message = f"{self._command} failed ({process.returncode}): {stderr[-300:]}"
            raise HardwareError(message)
        return text


def _kill_transcription(process: subprocess.Popen[str]) -> None:
    if sys.platform != "win32":
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        return

    # Killing cmd.exe alone leaves its whisper.exe child (and its open pipes/WAV).
    taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
    try:
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(  # noqa: S603
                [str(taskkill), "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
    finally:
        process.kill()


VIRTUAL_MIC_HINTS = ("voicemeeter", "virtual", "vb-audio", "매퍼", "mapper")
REAL_MIC_HINTS = ("microphone", "마이크")


def _input_settings(
    sounddevice: Any,  # noqa: ANN401
    requested: str | int | None,
    sample_rate: int,
) -> tuple[str | int, int]:
    """Prefer a physical mic and WASAPI shared mode over legacy Windows capture."""
    host_apis = sounddevice.query_hostapis()
    if requested is not None:
        selected = requested
        device = sounddevice.query_devices(selected, kind="input")
    else:
        selected = -1
        best = (-1, -1)
        for index, candidate in enumerate(sounddevice.query_devices()):
            if not candidate["max_input_channels"]:
                continue
            name = candidate["name"].lower()
            if any(hint in name for hint in VIRTUAL_MIC_HINTS):
                continue
            rank = (
                any(hint in name for hint in REAL_MIC_HINTS),
                host_apis[candidate["hostapi"]]["name"] == "Windows WASAPI",
            )
            if rank > best:
                selected, device, best = index, candidate, rank
        if selected == -1:
            raise HardwareError("no physical microphone found")
    # Shared WASAPI rejects non-mixer rates on some Windows devices.
    if host_apis[device["hostapi"]]["name"] == "Windows WASAPI":
        sample_rate = int(device["default_samplerate"])
    return selected, sample_rate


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
    """Decode mono PCM16 locally and resample it to Whisper's 16 kHz input."""
    try:
        import numpy as np
    except ImportError:
        return None
    with wave.open(str(wav_path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            return None
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if not frames:
        return None
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
    samples *= np.float32(1 / 32768)
    if rate == 16000:
        return samples
    from scipy.signal import resample_poly

    divisor = gcd(rate, 16000)
    return resample_poly(samples, 16000 // divisor, rate // divisor)
