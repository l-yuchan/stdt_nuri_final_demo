"""Arduino LED output over a serial line.

The board speaks the laptop-side protocol in ``docs/led-protocol.md``; this
class is the host half. It works unchanged on a Raspberry Pi over USB, and it
is the only place that imports ``serial``.
"""

from __future__ import annotations

import time
from typing import Any

import serial
from serial.tools import list_ports

from nuri_device.hardware.base import HardwareError

READY_PREFIX = "READY"
ACK_TIMEOUT_S = 2.0
SEND_ATTEMPTS = 3


def find_arduino_port() -> str | None:
    """Return the first Arduino-family serial port, or ``None``."""
    for port in list_ports.comports():
        if port.vid == 0x2341 or "Arduino" in (port.description or ""):
            return port.device
    return None


class ArduinoLed:
    """Drive the 16 map LEDs through the firmware in ``firmware/led_controller``."""

    def __init__(self, connection: serial.Serial) -> None:
        self._connection = connection
        self._states: dict[int, int] = {}

    @property
    def name(self) -> str:
        port = getattr(self._connection, "port", "sim")
        return f"arduino:{port}"

    @classmethod
    def connect(
        cls, port: str = "auto", baudrate: int = 115200, timeout: float = ACK_TIMEOUT_S
    ) -> ArduinoLed:
        """Open the port, wait for the board banner, and ping it."""
        device = find_arduino_port() if port == "auto" else port
        if not device:
            message = "no Arduino serial port found"
            raise HardwareError(message)
        try:
            connection = serial.Serial(
                device, baudrate=baudrate, timeout=timeout, write_timeout=timeout
            )
        except serial.SerialException as error:
            raise HardwareError(f"cannot open {device}: {error}") from error
        # Uno resets when the port opens; give the bootloader time and drop its banner.
        time.sleep(1.6)
        connection.reset_input_buffer()
        board = cls(connection)
        reply = board._command("P")
        if "PONG" not in reply:
            connection.close()
            raise HardwareError(f"{device} did not answer the ping: {reply!r}")
        return board

    def apply(self, states: dict[int, int]) -> None:
        self._send("C")
        for exhibit, state in sorted(states.items()):
            if state:
                self._send(f"S {int(exhibit)} {int(state)}")
        self._states = {int(key): int(value) for key, value in states.items() if value}

    def clear(self) -> None:
        self._send("C")
        self._states = {}

    def status(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "states": {str(key): value for key, value in sorted(self._states.items())},
        }

    def close(self) -> None:
        """Release the serial port."""
        self._connection.close()

    def _send(self, command: str, attempts: int = SEND_ATTEMPTS) -> str:
        """Send a command and require the ack that echoes *this* command.

        The board answers ``OK <command>``. A reply for another command (a
        delayed ack from a previous write) is not an acknowledgement and the
        command is sent again; otherwise the host would report an exhibit lit
        that the board never turned on.
        """
        expected = self._expected_reply(command)
        last: Exception | None = None
        for _attempt in range(attempts):
            try:
                reply = self._command(command, ("OK", "ERR", "PONG"))
            except (HardwareError, serial.SerialException, OSError) as error:
                last = error
                continue
            if reply.startswith("ERR"):
                raise HardwareError(f"board rejected {command!r}: {reply}")
            if not self._reply_matches(command, reply, expected):
                last = HardwareError(f"unexpected ack {reply!r} for {command!r}")
                continue
            return reply
        raise HardwareError(f"no matching ack for {command!r} after {attempts} attempts: {last}")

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
        except (serial.SerialException, OSError) as error:
            raise HardwareError(f"serial write failed: {error}") from error
        deadline = time.monotonic() + ACK_TIMEOUT_S
        while time.monotonic() < deadline:
            try:
                raw = self._connection.readline()
            except (serial.SerialException, OSError) as error:
                raise HardwareError(f"serial read failed: {error}") from error
            if not raw:
                continue
            line = raw.decode("ascii", errors="replace").strip()
            if line.startswith(accept):
                return line
        message = f"no accepted reply to {command!r} within {ACK_TIMEOUT_S}s"
        raise HardwareError(message)
