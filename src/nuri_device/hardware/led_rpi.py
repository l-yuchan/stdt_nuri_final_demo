"""Raspberry Pi GPIO LED output.

Untested on hardware (no Pi in this session). It is small on purpose: the map
from exhibit number to BCM pin is configurable, and the only behaviour beyond
the Arduino path is a local blink timer.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from nuri_device.hardware.base import HardwareError

DEFAULT_BCM_PINS: tuple[int, ...] = (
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
BLINK_INTERVAL_S = 0.5


class RpiGpioLed:
    """Light the 16 exhibits from the Pi header with ``gpiozero``."""

    def __init__(self, pins: tuple[int, ...] = DEFAULT_BCM_PINS) -> None:
        if len(pins) != 16:
            message = f"expected 16 BCM pins, got {len(pins)}"
            raise HardwareError(message)
        try:
            from gpiozero import LED
        except ImportError as error:
            raise HardwareError("gpiozero is not installed") from error
        self._devices = {index + 1: LED(pin) for index, pin in enumerate(pins)}
        self._states: dict[int, int] = {}
        self._stop = threading.Event()
        self._blink_thread: threading.Thread | None = None

    @property
    def name(self) -> str:
        return "rpi_gpio"

    def apply(self, states: dict[int, int]) -> None:
        self._stop.set()
        if self._blink_thread is not None:
            self._blink_thread.join(timeout=1.0)
            self._blink_thread = None
        for exhibit, device in self._devices.items():
            device.value = states.get(exhibit, 0) > 0
        self._states = {int(key): int(value) for key, value in states.items() if value}
        blinking = [key for key, value in self._states.items() if value == 2]
        if blinking:
            self._stop = threading.Event()
            self._blink_thread = threading.Thread(
                target=self._blink, args=(blinking, self._stop), daemon=True
            )
            self._blink_thread.start()

    def clear(self) -> None:
        self.apply({})

    def status(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "states": {str(key): value for key, value in sorted(self._states.items())},
        }

    def close(self) -> None:
        self._stop.set()
        for device in self._devices.values():
            device.off()
            device.close()

    def _blink(self, exhibits: list[int], stop: threading.Event) -> None:
        lit = False
        while not stop.is_set():
            lit = not lit
            for exhibit in exhibits:
                self._devices[exhibit].value = lit
            time.sleep(BLINK_INTERVAL_S)
