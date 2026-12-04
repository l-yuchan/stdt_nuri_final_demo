from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from serial.tools import list_ports

from nuri_device.server.arduino_ports import arduino_port_router

ENDPOINT = "/api/demo/arduino-ports"
EMPTY = dict(A=None, B=None, C=None, D=None)


def _client(runs_dir):
    app = FastAPI()
    app.include_router(arduino_port_router(runs_dir / "arduino-ports.json"))
    return TestClient(app)


@pytest.fixture
def enumerated_ports(monkeypatch):
    available = [
        SimpleNamespace(device="COM3", description="USB Serial"),
        SimpleNamespace(device="COM4", description="USB Serial Device"),
    ]
    monkeypatch.setattr(list_ports, "comports", lambda: available)
    return available


def test_reservations_save_and_reload(tmp_path, enumerated_ports):
    runs_dir = tmp_path / "runs"
    ports = [vars(port) for port in enumerated_ports]
    assignments = EMPTY | {"A": "COM3", "D": "COM4"}
    with _client(runs_dir) as client:
        assert client.get(ENDPOINT).json() == {"assignments": EMPTY, "ports": ports}
        response = client.put(ENDPOINT, json={"assignments": assignments})
        assert response.status_code == 200
        assert response.json() == {"assignments": assignments, "ports": ports}

    with _client(runs_dir) as client:
        response = client.get(ENDPOINT)
        assert response.status_code == 200
        assert response.json() == {"assignments": assignments, "ports": ports}


@pytest.mark.parametrize("duplicate", ["COM3", "com3"])
def test_duplicate_ports_are_rejected(tmp_path, enumerated_ports, duplicate):
    with _client(tmp_path) as client:
        assignments = EMPTY | {"A": "COM3", "B": duplicate}
        response = client.put(ENDPOINT, json={"assignments": assignments})
        assert response.status_code == 422
        assert "동시에 지정할 수 없습니다" in response.json()["detail"]
        assert client.get(ENDPOINT).json()["assignments"] == EMPTY


def test_unplugged_port_can_only_be_kept_in_original_slot_or_cleared(tmp_path, enumerated_ports):
    with _client(tmp_path) as client:
        original = EMPTY | {"A": "COM3"}
        assert client.put(ENDPOINT, json={"assignments": original}).status_code == 200
        enumerated_ports.pop(0)
        assert client.get(ENDPOINT).json() == {
            "assignments": original,
            "ports": [vars(enumerated_ports[0])],
        }

        updated = original | {"B": "COM4"}
        response = client.put(ENDPOINT, json={"assignments": updated})
        assert response.status_code == 200
        assert response.json()["assignments"] == updated

        moved = updated | {"A": None, "C": "COM3"}
        assert client.put(ENDPOINT, json={"assignments": moved}).status_code == 422
        assert client.get(ENDPOINT).json()["assignments"] == updated

        cleared = updated | {"A": None}
        response = client.put(ENDPOINT, json={"assignments": cleared})
        assert response.status_code == 200
        assert response.json()["assignments"] == cleared


def test_unknown_selection_does_not_overwrite_saved_configuration(tmp_path, enumerated_ports):
    with _client(tmp_path) as client:
        assignments = EMPTY | {"D": "COM4"}
        assert client.put(ENDPOINT, json={"assignments": assignments}).status_code == 200
        response = client.put(ENDPOINT, json={"assignments": EMPTY | {"B": "COM99"}})
        assert response.status_code == 422
        assert "현재 USB 목록에서 찾을 수 없습니다" in response.json()["detail"]
        assert client.get(ENDPOINT).json()["assignments"] == assignments


def test_all_slots_are_required(tmp_path, enumerated_ports):
    with _client(tmp_path) as client:
        response = client.put(ENDPOINT, json={"assignments": {"A": "COM3"}})
        assert response.status_code == 422
        assert "슬롯을 모두 보내고" in response.json()["detail"]


def test_corrupt_configuration_is_reported_and_not_overwritten(tmp_path, enumerated_ports):
    saved = tmp_path / "arduino-ports.json"
    saved.write_text("{", encoding="utf-8")
    with _client(tmp_path) as client:
        for response in (
            client.get(ENDPOINT),
            client.put(ENDPOINT, json={"assignments": EMPTY}),
        ):
            assert response.status_code == 500
            assert "설정을 읽을 수 없습니다" in response.json()["detail"]
    assert saved.read_text(encoding="utf-8") == "{"
