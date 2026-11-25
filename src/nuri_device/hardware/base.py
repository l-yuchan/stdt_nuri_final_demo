"""The only surface the pipeline knows about hardware.

Everything behind these protocols is replaceable by config: serial LEDs now,
GPIO LEDs on the Pi later; laptop microphone and speaker now, the same
interfaces with different devices later. No module outside ``hardware/`` may
import ``serial``, ``sounddevice``, ``gpiozero`` or play a sound.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class HardwareError(RuntimeError):
    """A requested device could not be opened or did not answer."""


class LedOutput(Protocol):
    """A 1F map output that can light exhibits by number."""

    @property
    def name(self) -> str:
        """Implementation label shown in the UI and the loop log."""

    def apply(self, states: dict[int, int]) -> None:
        """Set every exhibit: ``0`` off, ``1`` on, ``2`` blink."""

    def clear(self) -> None:
        """Turn every exhibit off."""

    def status(self) -> dict[str, Any]:
        """Return a JSON-friendly snapshot for ``/api/state``."""


@runtime_checkable
class Microphone(Protocol):
    """Records one utterance to a WAV file."""

    @property
    def name(self) -> str: ...

    def start(self) -> None:
        """Begin capturing; raises :class:`HardwareError` when unavailable."""

    def stop(self) -> Path:
        """Stop capturing and return the WAV path."""


@runtime_checkable
class Transcriber(Protocol):
    """Turns a WAV file into Korean text."""

    @property
    def name(self) -> str: ...

    def transcribe(self, wav_path: Path) -> str: ...


@runtime_checkable
class Speaker(Protocol):
    """Speaks one short Korean sentence."""

    @property
    def name(self) -> str: ...

    def speak(self, text: str) -> Path | None:
        """Speak the text, returning the audio file when one was written."""
