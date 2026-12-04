"""Route a demo map scene to four assigned USB LED boards."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from nuri_device.hardware.base import HardwareError
from nuri_device.hardware.led_arduino import ArduinoLed, BoardIdentityMismatch, Nano18Led

if TYPE_CHECKING:
    from nuri_device.config import LedConfig

LOGGER = logging.getLogger(__name__)
_SLOTS = "ABCD"
_RETRY_S = 15.0
_LEASE_S = 15.0
_IDENTIFY_PIN = 2
_IDENTIFY_PULSE_S = 0.65
_IDENTIFY_GAP_S = 0.15


@dataclass(slots=True)
class _Board:
    port: str | None
    state: str
    message: str
    led: ArduinoLed | Nano18Led | None = None
    retry_after: float = 0.0
    confirmed: dict[int, int] = field(default_factory=dict)
    confirmed_until: float = 0.0


class ArduinoMap:
    """Keep a single desired scene while individual boards come and go.

    The caller serializes operations, including periodic refresh and identify.
    Only an acknowledged query from the assigned board confirms active channels.
    """

    def __init__(self, wiring: dict[int, tuple[str, int]], config: LedConfig) -> None:
        self._wiring = wiring
        self._config = config
        self._backend = "arduino" if config.backend == "arduino" else "mock"
        self._nano = self._backend == "arduino" and config.demo_protocol == "nano18"
        self._boards = {
            slot: (
                _Board(None, "unassigned", "No serial port assigned.")
                if self._backend == "arduino"
                else _Board(None, "disabled", "Arduino output disabled.")
            )
            for slot in _SLOTS
        }
        self._target: dict[str, dict[int, int]] = {slot: {} for slot in _SLOTS}
        self._unmapped: tuple[int, ...] = ()
        self._limited: tuple[int, ...] = ()

    @property
    def name(self) -> str:
        return self._backend

    def apply(self, states: dict[int, int]) -> None:
        """Replace the scene, taking the first three requested LEDs per Nano18 board."""
        target: dict[str, dict[int, int]] = {slot: {} for slot in _SLOTS}
        unmapped = []
        limited = []
        for activity, state in states.items():
            if state == 0:
                continue
            wire = self._wiring.get(activity)
            if wire is None:
                unmapped.append(activity)
            else:
                slot, pin = wire
                if self._nano and len(target[slot]) == Nano18Led.MAX_ACTIVE:
                    limited.append(activity)
                else:
                    target[slot][pin] = 1 if self._nano else state
        self._target = target
        self._unmapped = tuple(sorted(unmapped))
        self._limited = tuple(sorted(limited))
        for slot, board in self._boards.items():
            if board.led is not None:
                try:
                    self._synchronize(board, board.led, target[slot], reset=True)
                except HardwareError as error:
                    self._fail(board, error)

    def clear(self) -> None:
        self.apply({})

    def refresh(
        self,
        assignments: dict[str, str | None],
        available_ports: set[str],
        *,
        force: bool = False,
    ) -> None:
        """Keep verified links alive; reconnect only on configured ports."""
        for slot, board in self._boards.items():
            port = assignments.get(slot)
            if self._backend == "mock":
                board.port = port
                continue
            if board.port != port:
                error = self._disconnect(board, clear=board.port in available_ports)
                if error is not None:
                    LOGGER.warning(
                        "Could not release LED board %s on %s: %s", slot, board.port, error
                    )
                board.port = port
                board.retry_after = 0.0
            if port is None:
                board.state, board.message = "unassigned", "No serial port assigned."
            elif port not in available_ports:
                error = self._disconnect(board)
                board.state = "offline"
                board.message = f"{port} is not connected."
                if error is not None:
                    board.message += f" {error}"
                board.retry_after = 0.0
            elif board.led is not None:
                try:
                    self._synchronize(board, board.led, self._target[slot])
                except HardwareError as error:
                    self._fail(board, error)

        if self._backend == "mock":
            return
        # Renew existing boards' leases before waiting for any bootloader or failed ping.
        for slot, board in self._boards.items():
            port = board.port
            if port is None or port not in available_ports or board.led is not None:
                continue
            if not force and time.monotonic() < board.retry_after:
                continue
            try:
                if self._nano:
                    led = Nano18Led.connect(port, self._config.baudrate, self._config.ack_timeout_s)
                else:
                    led = ArduinoLed.connect(
                        port,
                        self._config.baudrate,
                        self._config.ack_timeout_s,
                        expected_slot=slot,
                    )
                board.led = led
                self._synchronize(board, led, self._target[slot], reset=True)
            except HardwareError as error:
                self._fail(board, error)

    def identify(self, slot: str) -> None:
        """Pulse the assigned board's D2 LED, then restore the current scene."""
        board = self._boards.get(slot)
        if board is None:
            raise HardwareError(f"Unknown LED board slot {slot!r}.")
        led = board.led
        if led is None:
            raise HardwareError(f"LED board {slot} is not ready: {board.message}")
        target = self._target[slot]
        try:
            if isinstance(led, Nano18Led):
                led.clear()
                time.sleep(_IDENTIFY_GAP_S)
                led.apply({_IDENTIFY_PIN: 1})
            else:
                if _IDENTIFY_PIN in target:
                    led.set_channel(_IDENTIFY_PIN, 0)
                    time.sleep(_IDENTIFY_GAP_S)
                led.set_channel(_IDENTIFY_PIN, 1)
            time.sleep(_IDENTIFY_PULSE_S)
        finally:
            try:
                self._synchronize(board, led, target, reset=True)
            except HardwareError as error:
                self._fail(board, error)
                raise

    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        states = {}
        for activity, (slot, pin) in self._wiring.items():
            board = self._boards[slot]
            if now < board.confirmed_until and pin in board.confirmed:
                states[str(activity)] = board.confirmed[pin]
        return {
            "backend": self._backend,
            "boards": {
                slot: {"port": board.port, "state": board.state, "message": board.message}
                for slot, board in self._boards.items()
            },
            "states": states,
            "unmapped": list(self._unmapped),
            "limited": list(self._limited),
        }

    def close(self) -> None:
        """Best-effort clear and close every matched board independently."""
        for target in self._target.values():
            target.clear()
        self._unmapped = ()
        self._limited = ()
        for board in self._boards.values():
            error = self._disconnect(board, clear=True)
            if error is not None:
                board.state, board.message = "error", str(error)
            elif board.state == "ready":
                board.state, board.message = "offline", "Serial connection closed."

    @staticmethod
    def _synchronize(
        board: _Board,
        led: ArduinoLed | Nano18Led,
        target: dict[int, int],
        *,
        reset: bool = False,
    ) -> None:
        if reset:
            led.apply(target)
        queried_at = time.monotonic()
        actual = led.read_channels()
        if not reset and actual != target:
            led.apply(target)
            queried_at = time.monotonic()
            actual = led.read_channels()
        if actual != target:
            raise HardwareError(
                f"LED state did not match the scene: wanted {target}, read {actual}"
            )
        if isinstance(led, Nano18Led):
            lease = led.WATCHDOG_S
            message = "Nano18 firmware response verified; confirm the floor with the D2 test."
        else:
            lease = _LEASE_S
            message = "Board identity and LED state verified."
        board.confirmed, board.confirmed_until = actual, queried_at + lease
        board.state, board.message = "ready", message

    def _fail(self, board: _Board, error: HardwareError) -> None:
        cleanup_error = self._disconnect(board, clear=True)
        board.state = "mismatch" if isinstance(error, BoardIdentityMismatch) else "error"
        board.message = str(error)
        if cleanup_error is not None:
            board.message += f"; cleanup: {cleanup_error}"
        board.retry_after = time.monotonic() + _RETRY_S

    @staticmethod
    def _disconnect(board: _Board, *, clear: bool = False) -> HardwareError | None:
        led, board.led = board.led, None
        board.confirmed.clear()
        board.confirmed_until = 0.0
        if led is None:
            return None
        error = None
        if clear:
            try:
                led.clear()
            except HardwareError as caught:
                error = caught
        try:
            led.close()
        except HardwareError as caught:
            if error is None:
                error = caught
        return error
