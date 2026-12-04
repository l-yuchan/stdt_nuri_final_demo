"""On-demand microphone capture for one demo answer at a time."""

from __future__ import annotations

import secrets
import wave
from contextlib import suppress
from dataclasses import dataclass
from importlib.util import find_spec
from math import isfinite
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from threading import Lock, Timer
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from nuri_device.hardware.audio_in import CapturedAudio, SoundDeviceMicrophone
from nuri_device.hardware.base import HardwareError
from nuri_device.hardware.factory import build_transcriber

if TYPE_CHECKING:
    from nuri_device.config import AppConfig, AudioConfig

_STOP_GRACE_SECONDS = 10.0
_MIC_ERROR = "마이크를 사용할 수 없습니다. 연결과 사용 권한을 확인하거나 키보드로 입력해 주세요."
_STT_ERROR = "음성을 글자로 바꾸지 못했습니다. 다시 녹음하거나 키보드로 입력해 주세요."


def _voice_available(audio: AudioConfig) -> bool:
    # These lookups detect installation, not microphone, native library, or model health.
    if (
        audio.mic_backend != "sounddevice"
        or audio.transcriber not in ("faster_whisper", "whisper_cli")
        or not isfinite(audio.max_seconds)
        or audio.max_seconds <= 0
        or audio.sample_rate <= 0
        or find_spec("sounddevice") is None
    ):
        return False
    if audio.transcriber == "faster_whisper":
        return find_spec("faster_whisper") is not None
    return which(audio.whisper_cli) is not None


class _RecordingRequest(BaseModel):
    recording_id: str = Field(min_length=1, max_length=64)


@dataclass(slots=True)
class _Take:
    recording_id: str
    timer: Timer
    audio: CapturedAudio | None = None
    capture_failed: bool = False


class DemoVoice:
    """Own the input stream, deadline, and transient transcription for the kiosk."""

    def __init__(self, config: AppConfig) -> None:
        """Configure capture without opening the microphone."""
        self.max_seconds = config.audio.max_seconds
        self.available = _voice_available(config.audio)
        self._mic = SoundDeviceMicrophone(
            config.runs_dir / "audio",
            sample_rate=config.audio.sample_rate,
            max_seconds=self.max_seconds,
            device=config.audio.input_device,
        )
        self._transcriber = build_transcriber(config)
        self._lock = Lock()
        self._take: _Take | None = None
        self._transcribing = False
        self._guide_playing = False
        self._closed = False
        self.router = APIRouter(prefix="/api/demo/voice")
        self.router.add_api_route("/start", self._start, methods=["POST"])
        self.router.add_api_route("/stop", self._stop, methods=["POST"])
        self.router.add_api_route("/cancel", self._cancel, methods=["POST"], status_code=204)

    def try_begin_guide(self) -> bool:
        """Reserve playback while the microphone is idle, without waiting for it."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if self._closed or self._guide_playing or self._take is not None or self._transcribing:
                return False
            self._guide_playing = True
            return True
        finally:
            self._lock.release()

    def end_guide(self) -> None:
        """Allow recording again after guide output has ended."""
        with self._lock:
            self._guide_playing = False

    def _start(self) -> dict[str, str]:
        with self._lock:
            if not self.available or self._closed:
                raise HTTPException(503, "음성 입력을 사용할 수 없습니다. 키보드로 입력해 주세요.")
            if self._guide_playing:
                raise HTTPException(
                    409, "안내 음성이 재생 중입니다. 안내가 끝나면 F2를 눌러 다시 녹음해 주세요."
                )
            if self._take is not None or self._transcribing:
                raise HTTPException(
                    409, "이전 녹음을 처리하고 있습니다. 잠시 후 다시 시도해 주세요."
                )
            recording_id = secrets.token_urlsafe(24)
            timer = Timer(self.max_seconds, self._reach_limit, args=(recording_id,))
            timer.daemon = True
            try:
                self._mic.start()
                timer.start()
            except RuntimeError:
                with suppress(HardwareError):
                    self._mic.cancel()
                raise HTTPException(503, _MIC_ERROR) from None
            self._take = _Take(recording_id, timer)
        return {"recording_id": recording_id}

    def _require_take(self, recording_id: str) -> _Take:
        take = self._take
        if take is None or take.recording_id != recording_id:
            raise HTTPException(409, "이미 끝났거나 찾을 수 없는 녹음입니다. 다시 녹음해 주세요.")
        return take

    def _stop(self, request: _RecordingRequest, response: Response) -> dict[str, str]:
        with self._lock:
            take = self._require_take(request.recording_id)
            take.timer.cancel()
            self._take = None
            if take.capture_failed:
                raise HTTPException(503, _MIC_ERROR)
            try:
                audio = take.audio if take.audio is not None else self._mic.stop_capture()
            except HardwareError:
                raise HTTPException(503, _MIC_ERROR) from None
            self._transcribing = True

        try:
            if not audio.has_speech():
                raise HTTPException(
                    422, "말소리가 들리지 않았습니다. 다시 녹음하거나 키보드로 입력해 주세요."
                )
            text = self._transcribe(audio)
        finally:
            with self._lock:
                self._transcribing = False
        response.headers["Cache-Control"] = "no-store"
        return {"text": text}

    def _transcribe(self, audio: CapturedAudio) -> str:
        try:
            with TemporaryDirectory(prefix="nuri-voice-") as directory:
                wav_path = Path(directory) / "answer.wav"
                audio.write_wav(wav_path)
                try:
                    text = self._transcriber.transcribe(wav_path).strip()
                except Exception:
                    # Backend errors may include speech from stdout/stderr; don't expose them.
                    raise HTTPException(503, _STT_ERROR) from None
        except (OSError, wave.Error):
            raise HTTPException(503, _STT_ERROR) from None
        if not text:
            raise HTTPException(422, _STT_ERROR)
        return text

    def _cancel(self, request: _RecordingRequest) -> Response:
        with self._lock:
            take = self._require_take(request.recording_id)
            try:
                self._discard(take)
            except HardwareError:
                raise HTTPException(503, _MIC_ERROR) from None
        return Response(status_code=204)

    def _reach_limit(self, recording_id: str) -> None:
        with self._lock:
            take = self._take
            if take is None or take.recording_id != recording_id:
                return
            try:
                take.audio = self._mic.stop_capture()
            except HardwareError:
                take.capture_failed = True
            # The browser's stop at max_seconds may arrive just after this timer.
            take.timer = Timer(_STOP_GRACE_SECONDS, self._expire, args=(recording_id,))
            take.timer.daemon = True
            try:
                take.timer.start()
            except RuntimeError:
                self._discard(take)

    def _expire(self, recording_id: str) -> None:
        with self._lock:
            take = self._take
            if take is not None and take.recording_id == recording_id:
                self._discard(take)

    def _discard(self, take: _Take) -> None:
        self._take = None
        take.timer.cancel()
        if take.audio is None and not take.capture_failed:
            self._mic.cancel()

    def close(self) -> None:
        """Release the microphone and discard unsubmitted audio at shutdown."""
        with self._lock:
            self._closed = True
            if self._take is not None:
                with suppress(HardwareError):
                    self._discard(self._take)
