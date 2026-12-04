"""Build the hardware bundle from config, degrading loudly instead of crashing.

A missing board must not stop the demo: the kiosk still analyses text and draws
the map, and the note says the LEDs are simulated. The note is shown in the UI
and written to the loop log.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from nuri_device.hardware.audio_in import (
    FasterWhisperTranscriber,
    NullTranscriber,
    SoundDeviceMicrophone,
    WhisperCliTranscriber,
)
from nuri_device.hardware.audio_out import EspeakSpeaker, NullSpeaker, SapiSpeaker, detect_speaker
from nuri_device.hardware.base import HardwareError, LedOutput, Microphone, Speaker, Transcriber
from nuri_device.hardware.led_arduino import ArduinoLed
from nuri_device.hardware.led_mock import MockLed

if TYPE_CHECKING:
    from nuri_device.config import AppConfig

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class Hardware:
    """Everything the pipeline may touch, already chosen and constructed."""

    led: LedOutput
    microphone: Microphone | None
    transcriber: Transcriber
    speaker: Speaker
    notes: list[str] = field(default_factory=list)


def _build_led(config: AppConfig, notes: list[str]) -> LedOutput:
    if config.led.backend == "mock":
        return MockLed(config.runs_dir / "led-mock.jsonl")
    if config.led.backend == "rpi_gpio":
        from nuri_device.hardware.led_rpi import RpiGpioLed

        try:
            return RpiGpioLed(config.led.rpi_pins)
        except HardwareError as error:
            LOGGER.warning("rpi_gpio unavailable: %s", error)
            notes.append("라즈베리 GPIO를 열 수 없어 LED는 시뮬레이션 모드입니다")
            return MockLed(config.runs_dir / "led-mock.jsonl")
    try:
        return ArduinoLed.connect(
            config.led.serial_port, config.led.baudrate, config.led.ack_timeout_s
        )
    except HardwareError as error:
        LOGGER.warning("arduino unavailable: %s", error)
        notes.append("아두이노가 연결되어 있지 않아 LED는 시뮬레이션 모드입니다")
        return MockLed(config.runs_dir / "led-mock.jsonl")


def build_transcriber(config: AppConfig) -> Transcriber:
    """Build the configured speech-to-text backend."""
    if config.audio.transcriber == "faster_whisper":
        return FasterWhisperTranscriber(config.audio.whisper_model, config.audio.language)
    if config.audio.transcriber == "whisper_cli":
        return WhisperCliTranscriber(config.audio.whisper_cli)
    return NullTranscriber()


def build_speaker(config: AppConfig, *, keep_wav: bool = True) -> Speaker:
    """Build speech output, optionally keeping synthesized WAVs for diagnostics."""
    if not config.speaker.enabled or config.speaker.backend == "null":
        return NullSpeaker()
    output_dir = config.runs_dir / "audio" if keep_wav else None
    if config.speaker.backend == "sapi":
        return SapiSpeaker(output_dir, device=config.speaker.output_device)
    if config.speaker.backend == "espeak":
        return EspeakSpeaker()
    return detect_speaker(output_dir, config.speaker.output_device)


def build_hardware(config: AppConfig) -> Hardware:
    """Construct the selected implementations, noting every fallback."""
    notes: list[str] = []
    led = _build_led(config, notes)
    microphone: Microphone | None = None
    if config.audio.mic_backend == "sounddevice":
        microphone = SoundDeviceMicrophone(
            config.runs_dir / "audio",
            sample_rate=config.audio.sample_rate,
            max_seconds=config.audio.max_seconds,
            device=config.audio.input_device,
        )
    speaker = build_speaker(config)
    if speaker.name == "null" and config.speaker.enabled:
        notes.append("TTS 엔진을 찾지 못해 소리 안내는 생략합니다")
    return Hardware(
        led=led,
        microphone=microphone,
        transcriber=build_transcriber(config),
        speaker=speaker,
        notes=notes,
    )
