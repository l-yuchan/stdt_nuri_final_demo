"""Exercise map scenes against Nano18 and v2 serial boards without opening USB."""

from __future__ import annotations

from collections import deque

import pytest

from nuri_device.config import LedConfig
from nuri_device.hardware import led_arduino, led_map
from nuri_device.hardware.base import HardwareError


class Board:
    def __init__(self, slot, *, pong=None):
        self.pong = pong or f"PONG led-controller {slot} v2"
        self.received = []
        self.states = dict.fromkeys(range(2, 20), 0)
        self.closed = True
        self.override = {}
        self.reply = b""

    def write(self, data):
        assert not self.closed
        command = data.decode("ascii").rstrip("\n")
        self.received.append(command)
        if command in self.override:
            reply = self.override[command]
        elif command == "P":
            reply = self.pong
        elif command == "C":
            self.states = dict.fromkeys(self.states, 0)
            reply = "OK C"
        elif command == "Q":
            reply = "Q " + " ".join(f"{pin}:{mode}" for pin, mode in self.states.items())
        else:
            op, pin, mode = command.split()
            assert op == "S"
            assert int(pin) in self.states and int(mode) in (0, 1, 2)
            self.states[int(pin)] = int(mode)
            reply = f"OK {command}"
        self.reply = (reply + "\r\n").encode("ascii")
        return len(data)

    def flush(self):
        pass

    def readline(self):
        reply, self.reply = self.reply, b""
        return reply

    def reset_input_buffer(self):
        self.reply = b""

    def close(self):
        self.closed = True

    def active(self):
        return {pin: mode for pin, mode in self.states.items() if mode}


class NanoBoard:
    def __init__(self, clock, *, version="V1"):
        self.clock = clock
        self.version = version
        self.received = []
        self.mask = 1
        self.closed = True
        self.replies = deque()
        self.last_command = clock.monotonic()
        self.next_ack = None

    def write(self, data):
        assert not self.closed
        command = data.decode("ascii").strip()
        self.received.append(command)
        _, seq, *args = command.split()
        if seq == "HELLO":
            self.replies.extend([b"WP READY NA", f"NO18 {self.version}\r\n".encode()])
            return
        (payload,) = args
        if payload != "PING":
            mask = int(payload, 16)
            assert 0 <= mask <= 0x3FFFF and mask.bit_count() <= 3
            self.mask = mask
        self.last_command = self.clock.monotonic()
        if self.next_ack is not None:
            self.replies.extend(self.next_ack(seq))
            self.next_ack = None
        else:
            self.replies.append(f"WP ACK {seq} {self.mask:X}\r\n".encode())

    def flush(self):
        pass

    def readline(self, _size):
        if not self.replies:
            self.clock.sleep(0.1)
            return b""
        return self.replies.popleft()

    def reset_input_buffer(self):
        self.replies.clear()

    def close(self):
        self.closed = True

    def active(self):
        if self.clock.monotonic() - self.last_command > 10:
            self.mask = 0
        return {pin for pin in range(2, 20) if self.mask & (1 << (pin - 2))}


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def usb(monkeypatch):
    ports = {"COM3": Board("A"), "COM4": Board("B")}
    opened = []
    clock = Clock()

    def connect(port, **_):
        board = ports[port]
        assert board.closed
        board.closed = False
        opened.append(port)
        return board

    monkeypatch.setattr(led_arduino.serial, "Serial", connect)
    monkeypatch.setattr(led_arduino, "time", clock)
    monkeypatch.setattr(led_map, "time", clock)
    return ports, opened, clock


ASSIGNMENTS = {"A": "COM3", "B": "COM4"}
WIRING = {41: ("A", 2), 55: ("A", 11), 86: ("B", 19)}
V2_CONFIG = LedConfig(backend="arduino", demo_protocol="v2")


def test_wrong_identity_is_never_cleared_or_lit_and_retries_are_throttled(usb):
    ports, opened, clock = usb
    wrong = ports["COM3"] = Board("A", pong="PONG led-controller A v2 extra")
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 1, 86: 2})

    status = controller.status()
    assert status["boards"]["A"]["state"] == "mismatch"
    assert status["states"] == {"86": 2}
    assert wrong.received == ["P"]
    assert wrong.closed
    with pytest.raises(HardwareError, match="not ready"):
        controller.identify("A")

    clock.sleep(3)
    controller.refresh(ASSIGNMENTS, set(ports))
    assert opened.count("COM3") == 1
    controller.refresh(ASSIGNMENTS, set(ports), force=True)
    assert wrong.received == ["P", "P"]
    assert wrong.closed


def test_routes_global_ids_and_corrects_board_drift_from_complete_query(usb):
    ports, opened, clock = usb
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 1, 86: 2, 100: 1, 101: 0})

    a, b = ports.values()
    assert a.active() == {2: 1}
    assert b.active() == {19: 2}
    assert controller.status()["states"] == {"41": 1, "86": 2}
    assert controller.status()["unmapped"] == [100]

    # Lost lease or an unexpected board state must not be reported as the desired scene.
    clock.sleep(15.1)
    a.states[2] = 0
    a.states[7] = 1
    assert controller.status()["states"] == {}
    controller.refresh(ASSIGNMENTS, set(ports))
    assert opened == ["COM3", "COM4"]
    assert a.active() == {2: 1}
    assert b.active() == {19: 2}
    assert controller.status()["states"] == {"41": 1, "86": 2}


def test_reconnect_clears_then_restores_only_the_current_scene(usb):
    ports, _, _ = usb
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 1, 86: 2})
    unplugged = ports["COM3"]

    controller.refresh(ASSIGNMENTS, {"COM4"})
    assert unplugged.closed
    assert controller.status()["boards"]["A"]["state"] == "offline"
    assert controller.status()["states"] == {"86": 2}
    controller.apply({55: 2, 86: 1})

    replacement = ports["COM3"] = Board("A")
    replacement.states[2] = 1
    controller.refresh(ASSIGNMENTS, set(ports))
    assert replacement.received[:2] == ["P", "C"]
    assert replacement.active() == {11: 2}
    assert controller.status()["states"] == {"55": 2, "86": 1}

    controller.clear()
    assert all(not board.active() for board in ports.values())
    assert controller.status()["states"] == {}


def test_incomplete_query_releases_failed_board_without_hiding_the_other(usb):
    ports, _, _ = usb
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 1, 86: 2})
    ports["COM3"].override["Q"] = "Q 2:1"

    controller.refresh(ASSIGNMENTS, set(ports))

    status = controller.status()
    assert status["boards"]["A"]["state"] == "error"
    assert status["states"] == {"86": 2}
    assert ports["COM3"].closed
    assert not ports["COM3"].active()
    assert ports["COM4"].active() == {19: 2}


def test_identify_pulses_d2_and_restores_the_scene(usb, monkeypatch):
    ports, _, clock = usb
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 2, 55: 1, 86: 2})
    a, b = ports.values()
    observations = []

    def observe_sleep(seconds):
        observations.append((seconds, a.active(), b.active()))
        clock.now += seconds

    monkeypatch.setattr(clock, "sleep", observe_sleep)
    controller.identify("A")

    assert any(
        0.6 < seconds < 0.7 and pulse == {2: 1, 11: 1} and other == {19: 2}
        for seconds, pulse, other in observations
    )
    assert a.active() == {2: 2, 11: 1}
    assert b.active() == {19: 2}
    assert controller.status()["states"] == {"41": 2, "55": 1, "86": 2}


def test_close_clears_and_releases_remaining_boards_after_one_failure(usb):
    ports, _, _ = usb
    controller = led_map.ArduinoMap(WIRING, V2_CONFIG)
    controller.refresh(ASSIGNMENTS, set(ports))
    controller.apply({41: 1, 86: 2})
    ports["COM3"].override["C"] = "ERR failed to clear"

    controller.close()

    assert controller.status()["boards"]["A"]["state"] == "error"
    assert "failed to clear" in controller.status()["boards"]["A"]["message"]
    assert controller.status()["states"] == {}
    assert all(board.closed for board in ports.values())
    assert not ports["COM4"].active()


def test_mock_never_opens_a_port_or_confirms_a_desired_state(usb):
    ports, opened, _ = usb
    controller = led_map.ArduinoMap(WIRING, LedConfig())
    controller.refresh(ASSIGNMENTS, set(ports), force=True)
    controller.apply({41: 1, 99: 2})

    status = controller.status()
    assert status["backend"] == "mock"
    assert set(board["state"] for board in status["boards"].values()) == {"disabled"}
    assert status["states"] == {}
    assert status["unmapped"] == [99]
    with pytest.raises(HardwareError, match="not ready"):
        controller.identify("A")
    controller.close()
    assert opened == []


def test_four_boards_can_reuse_the_same_pin_without_cross_lighting(usb):
    ports, _, _ = usb
    ports.update({"COM6": Board("C"), "COM7": Board("D")})
    assignments = ASSIGNMENTS | {"C": "COM6", "D": "COM7"}
    wiring = {11: ("A", 2), 22: ("B", 2), 33: ("C", 2), 44: ("D", 2)}
    controller = led_map.ArduinoMap(wiring, V2_CONFIG)
    controller.refresh(assignments, set(ports))
    controller.apply({11: 1, 22: 2, 44: 2})
    assert [ports[assignments[slot]].active() for slot in "ABCD"] == [
        {2: 1},
        {2: 2},
        {},
        {2: 2},
    ]
    assert controller.status()["states"] == {"11": 1, "22": 2, "44": 2}
    controller.clear()
    assert all(not board.active() for board in ports.values())
    assert controller.status()["states"] == {}


def test_nano_scene_limits_per_board_identifies_and_recovers_after_watchdog(usb, monkeypatch):
    ports, _, clock = usb
    ports.update(COM3=NanoBoard(clock), COM4=NanoBoard(clock))
    board, other = ports.values()
    wiring = {90: ("A", 19), 80: ("A", 18), 70: ("A", 13), 60: ("A", 2), 50: ("B", 2)}
    controller = led_map.ArduinoMap(wiring, LedConfig(backend="arduino"))
    controller.refresh(ASSIGNMENTS, set(ports))
    assert board.received[:2] == ["WP HELLO", "WP 1 00000"]
    controller.apply({90: 1, 80: 2, 70: 2, 60: 2, 50: 2, 40: 1})
    assert board.active() == {19, 18, 13}
    assert other.active() == {2}
    assert controller.status()["states"] == {"90": 1, "80": 1, "70": 1, "50": 1}
    assert controller.status()["limited"] == [60]
    assert controller.status()["unmapped"] == [40]

    pulses = []
    with monkeypatch.context() as patch:

        def observe_sleep(seconds):
            pulses.append((board.active(), other.active()))
            clock.now += seconds

        patch.setattr(clock, "sleep", observe_sleep)
        controller.identify("A")
    assert pulses == [(set(), {2}), ({2}, {2})]
    assert board.active() == {19, 18, 13}

    clock.sleep(8)
    controller.refresh(ASSIGNMENTS, set(ports))
    clock.sleep(8)
    assert board.active() == {19, 18, 13}
    clock.sleep(2.1)
    assert not board.active()
    assert controller.status()["states"] == {}
    controller.refresh(ASSIGNMENTS, set(ports))
    assert board.active() == {19, 18, 13}
    assert other.active() == {2}
    controller.close()
    assert board.closed and other.closed
    assert not board.active() and not other.active()


def test_nano_ignores_stale_ack_and_drops_board_on_matching_wrong_mask(usb):
    ports, _, clock = usb
    board = ports["COM3"] = NanoBoard(clock)
    controller = led_map.ArduinoMap(WIRING, LedConfig(backend="arduino"))
    assignments = {"A": "COM3"}
    controller.refresh(assignments, set(ports))

    def stale_then_wrong(seq):
        return [f"WP ACK {int(seq) - 1} 1\n".encode(), f"WP ACK {seq} 0\r\n".encode()]

    board.next_ack = stale_then_wrong
    controller.apply({41: 1})
    assert controller.status()["boards"]["A"]["state"] == "error"
    assert "does not match" in controller.status()["boards"]["A"]["message"]
    assert controller.status()["states"] == {}
    assert board.closed and not board.active()


def test_nano_rejects_wrong_firmware_before_sending_mask(usb):
    ports, _, clock = usb
    board = ports["COM3"] = NanoBoard(clock, version="V2")
    controller = led_map.ArduinoMap(WIRING, LedConfig(backend="arduino"))
    controller.refresh({"A": "COM3"}, set(ports))
    controller.apply({41: 1})
    assert controller.status()["boards"]["A"]["state"] == "mismatch"
    assert board.closed
    assert set(board.received) == {"WP HELLO"}
