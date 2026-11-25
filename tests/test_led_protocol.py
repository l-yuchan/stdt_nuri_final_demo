"""Host half of the LED protocol, exercised against a firmware emulator.

There is no board attached in this session, so the emulator below implements
the same command grammar as ``firmware/led_controller/src/main.cpp``. It proves
the host formats commands and parses replies the firmware actually sends; it
does not prove the wiring.
"""

from __future__ import annotations

import pytest

from nuri_device.hardware.base import HardwareError
from nuri_device.hardware.led_arduino import ArduinoLed


class FirmwareSim:
    """Line-oriented imitation of the Uno sketch."""

    def __init__(self) -> None:
        self.states = {number: 0 for number in range(1, 17)}
        self.received: list[str] = []
        self._outbox: list[str] = []

    def write(self, data: bytes) -> int:
        command = data.decode("ascii").strip()
        self.received.append(command)
        self._outbox.append(self._handle(command))
        return len(data)

    def flush(self) -> None:
        return None

    def readline(self) -> bytes:
        return (self._outbox.pop(0) + "\n").encode("ascii") if self._outbox else b""

    def reset_input_buffer(self) -> None:
        self._outbox.clear()

    def _handle(self, command: str) -> str:
        head, _, rest = command.partition(" ")
        if head == "P":
            return "PONG led-controller 1f v1"
        if head == "C":
            self.states = {number: 0 for number in range(1, 17)}
            return "OK C"
        if head == "Q":
            return "Q " + " ".join(f"{number}:{state}" for number, state in self.states.items())
        if head == "S":
            parts = rest.split()
            if len(parts) != 2:
                return "ERR usage S <n> <0|1|2>"
            number, state = int(parts[0]), int(parts[1])
            if number not in self.states:
                return "ERR unknown exhibit"
            if state not in (0, 1, 2):
                return "ERR state must be 0, 1 or 2"
            self.states[number] = state
            return f"OK S {number} {state}"
        return "ERR unknown command"


def test_apply_sends_clear_then_state_and_the_board_ends_up_lit() -> None:
    board = FirmwareSim()
    led = ArduinoLed(board)
    led.apply({7: 1, 11: 2})
    assert board.received[0] == "C"
    assert board.states[7] == 1
    assert board.states[11] == 2
    assert sum(state for state in board.states.values()) == 3
    assert led.status()["states"] == {"7": 1, "11": 2}


def test_clear_turns_everything_off() -> None:
    board = FirmwareSim()
    led = ArduinoLed(board)
    led.apply({3: 1})
    led.clear()
    assert set(board.states.values()) == {0}
    assert led.status()["states"] == {}


def test_board_error_is_raised_not_swallowed() -> None:
    board = FirmwareSim()
    led = ArduinoLed(board)
    with pytest.raises(HardwareError, match="unknown exhibit"):
        led.apply({99: 1})


def test_status_starts_empty() -> None:
    led = ArduinoLed(FirmwareSim())
    assert led.status()["states"] == {}
    assert led.status()["backend"].startswith("arduino:")
