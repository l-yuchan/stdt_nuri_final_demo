"""Host half of the LED protocol, exercised against a firmware emulator.

There is no board attached in this session, so the emulator below implements
the same command grammar as ``firmware/led_controller/src/main.cpp``. It proves
the host formats commands and parses replies the firmware actually sends; it
does not prove the wiring.
"""

from __future__ import annotations

import pytest
import serial

from nuri_device.hardware.base import HardwareError
from nuri_device.hardware.led_arduino import ArduinoLed


class FirmwareSim:
    """Line-oriented imitation of the Uno sketch."""

    def __init__(self, banner: bool = False, drop_writes: int = 0) -> None:
        self.states = {number: 0 for number in range(1, 17)}
        self.received: list[str] = []
        self.queued: list[str] = []
        self._outbox: list[str] = []
        self._banner = banner
        self.drop_writes = drop_writes

    def write(self, data: bytes) -> int:
        if self.drop_writes > 0:
            self.drop_writes -= 1
            raise serial.SerialException("device disconnected")
        command = data.decode("ascii").strip()
        self.received.append(command)
        if self._banner:
            self._banner = False
            self._outbox.append("READY led-controller 1f v1")
        if self.queued:
            self._outbox.extend(self.queued)
            self.queued.clear()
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


def test_ping_and_query_round_trip() -> None:
    board = FirmwareSim(banner=True)
    led = ArduinoLed(board)
    assert led._command("P", ("PONG",)) == "PONG led-controller 1f v1"
    assert led._command("S 7 2", ("OK",)) == "OK S 7 2"
    reply = led._command("Q", ("Q",))
    assert "7:2" in reply


def test_a_late_boot_banner_is_not_taken_as_an_ack() -> None:
    board = FirmwareSim(banner=True)
    led = ArduinoLed(board)
    assert led._send("C") == "OK C"
    assert set(board.states.values()) == {0}


def test_a_dropped_write_is_retried() -> None:
    board = FirmwareSim(drop_writes=1)
    led = ArduinoLed(board)
    led.apply({5: 1})
    assert board.states[5] == 1


def test_a_dead_link_raises_hardware_error() -> None:
    board = FirmwareSim(drop_writes=99)
    led = ArduinoLed(board)
    with pytest.raises(HardwareError, match="no matching ack"):
        led.apply({1: 1})


def test_a_stale_ack_for_another_command_is_not_accepted() -> None:
    """A delayed OK for the previous command must not acknowledge this one."""
    board = FirmwareSim()
    board.queued.append("OK C")
    led = ArduinoLed(board)
    led.apply({7: 1})
    assert board.states[7] == 1
    assert led.status()["states"] == {"7": 1}


def test_expected_reply_echoes_the_command() -> None:
    assert ArduinoLed._expected_reply("P") == "PONG"
    assert ArduinoLed._expected_reply("C") == "OK C"
    assert ArduinoLed._expected_reply("S 12 2") == "OK S 12 2"


def test_ping_accepts_the_versioned_pong() -> None:
    led = ArduinoLed(FirmwareSim())
    assert led._send("P") == "PONG led-controller 1f v1"


class LostSetSim(FirmwareSim):
    """Drops the first ``S 7 1`` write and leaves a near-miss ack behind."""

    def __init__(self) -> None:
        super().__init__()
        self.lose = True

    def write(self, data: bytes) -> int:
        command = data.decode("ascii").strip()
        if command == "S 7 1" and self.lose:
            self.lose = False
            self.received.append(command)
            self._outbox.append("OK S 7 10")
            return len(data)
        return super().write(data)


def test_a_near_miss_ack_does_not_acknowledge_a_dropped_set() -> None:
    """``OK S 7 10`` must not stand in for ``OK S 7 1``."""
    board = LostSetSim()
    led = ArduinoLed(board)
    led.apply({7: 1})
    assert board.states[7] == 1
    assert board.received.count("S 7 1") == 2  # the dropped one, then the resend
