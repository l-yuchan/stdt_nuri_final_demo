"""Korean speech output.

Windows uses SAPI (the ``Microsoft Heami`` voice) to synthesize a WAV, then
plays it through a chosen speaker. Playback goes through ``sounddevice`` rather
than ``winsound`` because this laptop's default output is a display audio
device: the sentence would leave through the monitor, not the laptop speakers
the microphone can hear. The Pi path uses ``espeak-ng``.

Neither the pipeline nor the server knows which one is running.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import wave
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from nuri_device.hardware.base import HardwareError

DEFAULT_VOICE = "Microsoft Heami Desktop"
VIRTUAL_OUTPUT_HINTS = ("voicemeeter", "vb-audio", "virtual", "매퍼", "mapper")
DISPLAY_OUTPUT_HINTS = (
    "aaa(",
    "hd audio driver for display",
    "display audio",
    "nvidia",
    "amd high definition",
)
REAL_OUTPUT_HINTS = ("speaker", "스피커", "realtek", "headphone", "헤드폰")


class SapiSpeaker:
    """Synthesize with Windows SAPI and play the WAV on a real speaker."""

    def __init__(
        self,
        output_dir: Path | None,
        voice: str = DEFAULT_VOICE,
        device: str | int | None = None,
    ) -> None:
        self._output_dir = output_dir
        self._voice = voice
        self._device_request = device

    @property
    def name(self) -> str:
        return "sapi"

    def speak(self, text: str) -> Path | None:
        if self._output_dir is None:
            with TemporaryDirectory(prefix="nuri-tts-") as directory:
                path = Path(directory) / "guide.wav"
                _write_sapi_wav(path, text, self._voice)
                _play_wav(path, self._device_request)
            return None
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S-%f")
        path = self._output_dir / f"tts-{stamp}.wav"
        _write_sapi_wav(path, text, self._voice)
        _play_wav(path, self._device_request)
        return path


def _write_sapi_wav(path: Path, text: str, voice_name: str) -> None:
    """Create a 22.05 kHz, 16-bit mono WAV using SAPI on this thread."""
    import pythoncom
    from win32com.client import Dispatch

    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    except pythoncom.com_error as error:
        raise HardwareError(f"cannot initialize SAPI: {error}") from error

    voice = voices = stream = None
    try:
        voice = Dispatch("SAPI.SpVoice")
        voices = voice.GetVoices(f"Name={voice_name}")
        if not voices.Count:
            raise HardwareError(f"SAPI voice not installed: {voice_name}")
        voice.Voice = voices.Item(0)
        stream = Dispatch("SAPI.SpFileStream")
        stream.Format.Type = 22  # SAFT22kHz16BitMono
        stream.Open(str(path), 3)  # SSFMCreateForWrite
        try:
            voice.AudioOutputStream = stream
            voice.Speak(text, 16)  # SVSFIsNotXML
        finally:
            stream.Close()
    except pythoncom.com_error as error:
        raise HardwareError(f"SAPI synthesis failed: {error}") from error
    finally:
        voice = voices = stream = None
        pythoncom.CoUninitialize()


class EspeakSpeaker:
    """Speak through ``espeak-ng`` (Raspberry Pi path)."""

    def __init__(self, voice: str = "ko", speed: int = 150) -> None:
        self._voice = voice
        self._speed = speed

    @property
    def name(self) -> str:
        return "espeak-ng"

    def speak(self, text: str) -> Path | None:
        binary = shutil.which("espeak-ng")
        if binary is None:
            message = "espeak-ng is not installed"
            raise HardwareError(message)
        try:
            subprocess.run(  # noqa: S603
                [binary, "-v", self._voice, "-s", str(self._speed), text],
                capture_output=True,
                check=True,
                text=True,
            )
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            raise HardwareError(f"espeak-ng failed: {error}") from error
        return None


class NullSpeaker:
    """Say nothing; keeps the pipeline path identical."""

    def __init__(self, note: str = "speaker disabled") -> None:
        self._note = note

    @property
    def name(self) -> str:
        return "null"

    def speak(self, text: str) -> Path | None:
        del text
        return None


def detect_speaker(
    output_dir: Path | None, device: str | int | None = None
) -> SapiSpeaker | EspeakSpeaker | NullSpeaker:
    """Pick the speaker available on this platform."""
    if sys.platform == "win32":
        return SapiSpeaker(output_dir, device=device)
    if shutil.which("espeak-ng"):
        return EspeakSpeaker()
    return NullSpeaker("no TTS engine found")


def pick_output_device(sounddevice: Any, requested: str | int | None) -> str | int | None:  # noqa: ANN401
    """Resolve a playback device name, skipping display audio and virtual cables.

    Names are returned, not indices: PortAudio re-enumerates host APIs between
    queries, so a stale index can point at another endpoint (this laptop once
    sent the voice prompt into a Voicemeeter cable that way).
    """
    if requested is not None:
        return requested
    try:
        devices = sounddevice.query_devices()
    except Exception:
        return None
    candidates: list[tuple[str, str]] = []
    for device in devices:
        if device["max_output_channels"] < 1:
            continue
        name = str(device["name"])
        lowered = name.lower()
        if any(hint in lowered for hint in VIRTUAL_OUTPUT_HINTS):
            continue
        if any(hint in lowered for hint in DISPLAY_OUTPUT_HINTS):
            continue
        candidates.append((name, lowered))
    for name, lowered in candidates:
        if any(hint in lowered for hint in REAL_OUTPUT_HINTS):
            return name
    return candidates[0][0] if candidates else None


def _resolve_index(sounddevice: Any, target: Any) -> Any:  # noqa: ANN401
    """Turn a device name into the current index for that endpoint.

    Names repeat across host APIs (MME, DirectSound, WASAPI), and PortAudio
    refuses an ambiguous name, so the lookup happens right before the device is
    opened and the first matching endpoint wins.
    """
    if not isinstance(target, str):
        return target
    try:
        devices = sounddevice.query_devices()
    except Exception:
        return target
    for index, device in enumerate(devices):
        if device["max_output_channels"] < 1:
            continue
        if str(device["name"]) == target:
            return index
    return target


def _play_wav(path: Path, device: str | int | None) -> None:
    """Play a WAV through sounddevice, falling back to winsound."""
    try:
        import numpy as np
        import sounddevice as sounddevice

        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
        if width != 2:
            raise HardwareError("only 16-bit WAV playback is supported")
        samples = np.frombuffer(frames, dtype=np.int16)
        if channels > 1:
            samples = samples.reshape(-1, channels)
        target = _resolve_index(sounddevice, pick_output_device(sounddevice, device))
        sounddevice.play(samples, rate, device=target)
        sounddevice.wait()
        return
    except HardwareError:
        raise
    except Exception as error:
        try:
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME)
        except Exception as fallback_error:
            message = f"cannot play {path}: {error} / {fallback_error}"
            raise HardwareError(message) from fallback_error
