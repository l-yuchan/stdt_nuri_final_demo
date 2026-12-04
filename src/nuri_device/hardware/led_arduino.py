"""Arduino LED output over a serial line.

The board speaks the laptop-side protocol in ``docs/led-protocol.md``; this
class is the host half. It works unchanged on a Raspberry Pi over USB, and it
is the only place that imports ``serial``.
"""

from __future__ import annotations

import re
import time
from contextlib import suppress
from typing import Any

import serial
from serial.tools import list_ports

from nuri_device.hardware.base import HardwareError

READY_PREFIX = "READY"
ACK_TIMEOUT_S = 2.0
SEND_ATTEMPTS = 3
_DEMO_CHANNELS = range(2, 20)


class BoardIdentityMismatch(HardwareError):
    """A serial device answered but did not identify as the expected board."""


def find_arduino_port() -> str | None:
    """Return the first Arduino-family serial port, or ``None``."""
    for port in list_ports.comports():
        if port.vid == 0x2341 or "Arduino" in (port.description or ""):
            return port.device
    return None


def list_serial_ports() -> list[tuple[str, str]]:
    """List serial port names and descriptions in selection order."""
    return [
        (port.device, port.description or port.device)
        for port in sorted(list_ports.comports(), key=lambda port: port.device)
    ]


class ArduinoLed:
    """Drive one LED controller over its serial line protocol."""

    def __init__(
        self,
        connection: serial.Serial,
        *,
        timeout: float = ACK_TIMEOUT_S,
        attempts: int = SEND_ATTEMPTS,
    ) -> None:
        self._connection = connection
        self._timeout = timeout
        self._attempts = attempts
        self._states: dict[int, int] = {}

    @property
    def name(self) -> str:
        port = getattr(self._connection, "port", "sim")
        return f"arduino:{port}"

    @classmethod
    def connect(
        cls,
        port: str = "auto",
        baudrate: int = 115200,
        timeout: float = ACK_TIMEOUT_S,
        *,
        expected_slot: str | None = None,
    ) -> ArduinoLed:
        """Open and verify the prototype v1 board or an explicitly assigned v2 slot."""
        device = find_arduino_port() if port == "auto" else port
        if not device:
            message = "no Arduino serial port found"
            raise HardwareError(message)
        try:
            connection = serial.Serial(
                device, baudrate=baudrate, timeout=timeout, write_timeout=timeout
            )
        except OSError as error:
            raise HardwareError(f"cannot open {device}: {error}") from error
        # Let the Uno bootloader finish after opening the port resets the board.
        # The map backs off a failed board instead of retrying inline and delaying the others.
        attempts = SEND_ATTEMPTS if expected_slot is None else 1
        board = cls(connection, timeout=timeout, attempts=attempts)
        expected = (
            "PONG led-controller 1f v1"
            if expected_slot is None
            else f"PONG led-controller {expected_slot} v2"
        )
        try:
            time.sleep(1.6)
            connection.reset_input_buffer()
            reply = board._command("P", ("ERR", "PONG"))
            if reply.startswith("ERR"):
                raise HardwareError(f"{device} rejected the ping: {reply!r}")
            if reply != expected:
                raise BoardIdentityMismatch(f"{device}: expected {expected!r}, got {reply!r}")
        except (HardwareError, OSError) as error:
            with suppress(HardwareError):
                board.close()
            if isinstance(error, OSError):
                raise HardwareError(f"cannot initialize {device}: {error}") from error
            raise
        return board

    def apply(self, states: dict[int, int]) -> None:
        self.clear()
        for channel, state in sorted(states.items()):
            if state:
                self.set_channel(int(channel), int(state))

    def clear(self) -> None:
        self._send("C")
        self._states = {}

    def set_channel(self, channel: int, state: int) -> None:
        """Set one firmware channel (exhibit in v1, physical pin in v2)."""
        self._send(f"S {channel} {state}")
        if state:
            self._states[channel] = state
        else:
            self._states.pop(channel, None)

    def read_channels(self) -> dict[int, int]:
        """Read v2 output modes, requiring every channel whether active or not."""
        reply = self._command("Q", ("Q", "ERR"))
        fields = reply.split()
        received: dict[int, int] = {}
        try:
            if fields[0] != "Q" or len(fields) != len(_DEMO_CHANNELS) + 1:
                raise ValueError
            for field in fields[1:]:
                pin, state = map(int, field.split(":"))
                if pin not in _DEMO_CHANNELS or state not in (0, 1, 2) or pin in received:
                    raise ValueError
                received[pin] = state
        except ValueError as error:
            raise HardwareError(f"invalid v2 Q response: {reply!r}") from error
        return {pin: state for pin, state in received.items() if state}

    def status(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "states": {str(key): value for key, value in sorted(self._states.items())},
        }

    def close(self) -> None:
        """Release the serial port."""
        try:
            self._connection.close()
        except OSError as error:
            raise HardwareError(f"serial close failed: {error}") from error

    def _send(self, command: str) -> str:
        """Send a command and require the ack that echoes *this* command.

        The board answers ``OK <command>``. A reply for another command (a
        delayed ack from a previous write) is not an acknowledgement and the
        command is sent again; otherwise the host would report an exhibit lit
        that the board never turned on.
        """
        expected = self._expected_reply(command)
        last: Exception | None = None
        for _attempt in range(self._attempts):
            try:
                reply = self._command(command, ("OK", "ERR", "PONG"))
            except HardwareError as error:
                last = error
                continue
            if reply.startswith("ERR"):
                raise HardwareError(f"board rejected {command!r}: {reply}")
            if not self._reply_matches(command, reply, expected):
                last = HardwareError(f"unexpected ack {reply!r} for {command!r}")
                continue
            return reply
        raise HardwareError(
            f"no matching ack for {command!r} after {self._attempts} attempts: {last}"
        )

    @staticmethod
    def _expected_reply(command: str) -> str:
        """The reply the firmware echoes for ``command``."""
        return "PONG" if command.strip() == "P" else f"OK {command.strip()}"

    @staticmethod
    def _reply_matches(command: str, reply: str, expected: str) -> bool:
        """Compare the echo exactly for C/S so a near-miss cannot pass.

        ``OK S 7 10`` must not acknowledge ``S 7 1``. Ping is the one command
        whose reply carries a version suffix.
        """
        if command.strip() == "P":
            return reply.startswith("PONG")
        return reply == expected

    def _command(self, command: str, accept: tuple[str, ...] = ("OK", "ERR", "PONG", "Q")) -> str:
        """Write one line and return the first reply starting with an accepted prefix.

        Anything else on the wire (a late ``READY`` banner, a bootloader message)
        is skipped rather than mistaken for the acknowledgement of this command.
        """
        try:
            self._connection.write(f"{command}\n".encode("ascii"))
            self._connection.flush()
        except OSError as error:
            raise HardwareError(f"serial write failed: {error}") from error
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            try:
                raw = self._connection.readline()
            except OSError as error:
                raise HardwareError(f"serial read failed: {error}") from error
            if not raw:
                continue
            line = raw.decode("ascii", errors="replace").rstrip("\r\n")
            if line.startswith(accept):
                return line
        message = f"no accepted reply to {command!r} within {self._timeout}s"
        raise HardwareError(message)


class Nano18Led:
    """Drive the WhichPing Nano18 firmware already used by the LED tester."""

    MAX_ACTIVE = 3
    WATCHDOG_S = 10.0
    _READY = "WP READY NANO18 V1"
    _MASK = re.compile(r"[0-9A-Fa-f]{1,5}")

    def __init__(self, connection: serial.Serial, timeout: float) -> None:
        self._connection = connection
        self._timeout = timeout
        self._seq = 0
        self._partial = bytearray()

    @classmethod
    def connect(cls, port: str, baudrate: int, timeout: float) -> Nano18Led:
        """Wait through USB reset, verify the firmware, and require all-off ACK."""
        try:
            connection = serial.Serial(port, baudrate=baudrate, timeout=0.1, write_timeout=timeout)
        except OSError as error:
            raise HardwareError(f"cannot open {port}: {error}") from error
        board = cls(connection, timeout)
        try:
            connection.reset_input_buffer()
            deadline = time.monotonic() + 6.0
            next_hello = 0.0
            while (now := time.monotonic()) < deadline:
                if now >= next_hello:
                    board._write("WP HELLO")
                    next_hello = now + 0.6
                if board._readline() == cls._READY:
                    board._exchange(0, allow_ready=True)
                    return board
            raise BoardIdentityMismatch(f"{port}: no WhichPing Nano18 firmware response.")
        except (HardwareError, OSError) as error:
            with suppress(HardwareError):
                board.close()
            if isinstance(error, OSError):
                raise HardwareError(f"cannot initialize {port}: {error}") from error
            raise

    def apply(self, states: dict[int, int]) -> None:
        if len(states) > self.MAX_ACTIVE or any(
            pin not in _DEMO_CHANNELS or state != 1 for pin, state in states.items()
        ):
            raise HardwareError("Nano18 requires at most three solid LED outputs per board.")
        self._exchange(sum(1 << (pin - 2) for pin in states))

    def clear(self) -> None:
        self._exchange(0)

    def read_channels(self) -> dict[int, int]:
        """Renew the watchdog and read the board's actual mask."""
        mask = self._exchange()
        return {pin: 1 for pin in _DEMO_CHANNELS if mask & (1 << (pin - 2))}

    def close(self) -> None:
        try:
            self._connection.close()
        except OSError as error:
            raise HardwareError(f"serial close failed: {error}") from error

    def _write(self, command: str) -> None:
        try:
            self._connection.write(f"{command}\n".encode("ascii"))
            self._connection.flush()
        except OSError as error:
            raise HardwareError(f"serial write failed: {error}") from error

    def _readline(self) -> str | None:
        try:
            raw = self._connection.readline(64)
        except OSError as error:
            raise HardwareError(f"serial read failed: {error}") from error
        if len(self._partial) + len(raw) >= 64:
            raise HardwareError("overlong Nano18 serial response")
        if not raw.endswith(b"\n"):
            self._partial.extend(raw)
            return None
        if self._partial:
            self._partial.extend(raw)
            raw = bytes(self._partial)
            self._partial.clear()
        return raw.decode("ascii", errors="replace").rstrip("\r\n")

    def _exchange(self, mask: int | None = None, *, allow_ready: bool = False) -> int:
        self._seq = self._seq % 2147483647 + 1
        seq = str(self._seq)
        payload = "PING" if mask is None else f"{mask:05X}"
        self._write(f"WP {seq} {payload}")
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            line = self._readline()
            if line is None:
                continue
            if line == self._READY and not allow_ready:
                raise HardwareError("Nano18 restarted during communication.")
            fields = line.split()
            if fields[:3] == ["WP", "ERR", seq]:
                raise HardwareError(f"Nano18 rejected {payload!r}: {line}")
            if fields[:3] != ["WP", "ACK", seq]:
                continue
            if len(fields) != 4 or not self._MASK.fullmatch(fields[3]):
                raise HardwareError(f"invalid Nano18 ACK: {line!r}")
            received = int(fields[3], 16)
            if received >= 1 << len(_DEMO_CHANNELS) or received.bit_count() > self.MAX_ACTIVE:
                raise HardwareError(f"invalid Nano18 output mask: {fields[3]!r}")
            if mask is not None and received != mask:
                raise HardwareError(f"Nano18 ACK mask {received:05X} does not match {payload}")
            return received
        raise HardwareError(f"no Nano18 ACK for {payload!r} within {self._timeout}s")
