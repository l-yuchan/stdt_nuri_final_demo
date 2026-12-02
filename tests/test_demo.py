"""Keyboard interview through the same endpoints the kiosk uses."""

from __future__ import annotations

import json
import sqlite3
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from shutil import copyfile, copytree
from threading import Event
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from serial.tools import list_ports

from nuri_device.config import AppConfig
from nuri_device.ml.scorer import AreaScorer
from nuri_device.server import demo
from nuri_device.server.demo import create_demo_app
from nuri_device.server.demo_receipts import SavedReceipt


def _start(client: TestClient, kind: str = "interview") -> str:
    response = client.post("/api/demo/session", json={"kind": kind})
    assert response.status_code == 200
    return response.json()["session_id"]


def _submit(
    client: TestClient,
    *answers: tuple[str, str | None],
    version: str = "pilot-0.1",
    session_id: str | None = None,
) -> Response:
    return client.post(
        "/api/demo/interview",
        json={
            "session_id": _start(client) if session_id is None else session_id,
            "version": version,
            "answers": [{"question_id": key, "text": answer} for key, answer in answers],
        },
    )


def _scene(client: TestClient, session_id: str, text: str = "가상의 장면입니다.") -> Response:
    return _submit(client, ("Q1", text), ("Q2", None), ("Q3", None), session_id=session_id)


def _reset(client: TestClient, session_id: str) -> dict[str, Any]:
    response = client.post("/api/demo/reset", json={"session_id": session_id})
    assert response.status_code == 200
    return response.json()


def _replay(client: TestClient, session_id: str, code: str) -> Response:
    return client.post("/api/demo/replay", json={"session_id": session_id, "code": code})


def _art_score(_self: AreaScorer, _text: str) -> dict[str, Any]:
    return {"areas": [{"area": "의사소통"}, {"area": "예술경험"}]}


def test_software_demo_cannot_scan_or_assign_arduino_ports(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_scan() -> None:
        pytest.fail("Software mode must not enumerate serial ports")

    monkeypatch.setattr(list_ports, "comports", unexpected_scan)
    endpoint = "/api/demo/arduino-ports"
    assignments = {"A": "COM3", "B": None, "C": None, "D": None}
    with TestClient(create_demo_app(config)) as client:
        catalog = client.get("/api/demo").json()
        assert catalog["arduino"] is False
        assert catalog.keys().isdisjoint({"layout", "exhibits"})
        assert client.get(endpoint).status_code == 404
        assert client.put(endpoint, json={"assignments": assignments}).status_code == 404
        assert client.get("/api/demo/led").json()["backend"] == "mock"
        assert client.post("/api/demo/led/reconnect").status_code == 200


def test_arduino_demo_exposes_port_assignments(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = replace(config, led=replace(config.led, backend="arduino"))
    port = {"device": "COM3", "description": "USB Serial"}
    monkeypatch.setattr(list_ports, "comports", lambda: [SimpleNamespace(**port)])
    with TestClient(create_demo_app(config)) as client:
        assert client.get("/api/demo").json()["arduino"] is True
        response = client.get("/api/demo/arduino-ports")
        assert response.status_code == 200
        assert response.json() == {
            "assignments": {"A": None, "B": None, "C": None, "D": None},
            "ports": [port],
        }


def test_interview_uses_the_shipped_model_and_official_art(config: AppConfig) -> None:
    example = config.ml.model_dir.parent / "examples" / "inputs" / "parent_01_art.txt"
    first, second, third, fourth = example.read_text(encoding="utf-8").splitlines()
    with TestClient(create_demo_app(config)) as client:
        answer = f"{first}\n{second}"
        result = _submit(
            client,
            ("Q1", answer),
            ("Q2", None),
            ("Q3", f"{third}\n{fourth}"),
        )
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        payload = result.json()
        assert payload["character"]["name"] == "루루상상이"
        assert payload["character"]["id"] == "15"
        prefix, encoded = payload["character"]["image_url"].split(",", 1)
        artwork = b64decode(encoded, validate=True)
        assert prefix == "data:image/jpeg;base64"
        assert artwork.startswith(b"\xff\xd8")
        assert artwork == client.get("/static/sangsangi/15.jpg").content
        assert payload["character"]["art_version"] == sha256(artwork).hexdigest()
        recommendation = payload["recommendation"]
        assert recommendation["provisional"]
        assert recommendation["primary"]["title"] == "알록달록 물총 그림"
        assert [activity["id"] for activity in recommendation["secondary"]] == [10, 9]
        assert answer not in result.text
        assert payload["layout"] == json.loads(
            (config.data_dir / "floor1_layout.json").read_bytes()
        )
        assert payload["ticket"]["qr_image_url"].startswith("data:image/svg+xml;base64,")
        assert payload["led_unavailable"] == []


def test_scores_answers_once_in_question_order(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def score(_self: AreaScorer, text: str) -> dict[str, Any]:
        calls.append(text)
        return {"areas": [{"area": "의사소통"}, {"area": "예술경험"}]}

    monkeypatch.setattr(AreaScorer, "score", score)
    with TestClient(create_demo_app(config)) as client:
        result = _submit(
            client,
            ("Q3", " 새 물감으로 종이를 꾸몄어요 "),
            ("Q1", "책 이야기를 친구에게 들려줬어요"),
            ("Q2", "  "),
        )
        assert result.status_code == 200
        assert result.json()["character"]["name"] == "라라상상이"
        assert calls == ["책 이야기를 친구에게 들려줬어요\n새 물감으로 종이를 꾸몄어요"]


@pytest.mark.parametrize(
    ("answers", "version", "status"),
    [
        ((("Q1", None), ("Q2", "  "), ("Q3", "\n")), "pilot-0.1", 400),
        ((("Q1", "그림을 그렸어요"), ("Q1", None), ("Q3", None)), "pilot-0.1", 422),
        ((("Q1", "그림을 그렸어요"), ("Q2", None)), "pilot-0.1", 422),
        ((("Q1", "그림을 그렸어요"), ("Q2", None), ("Q3", None)), "old", 409),
    ],
)
def test_invalid_interview_does_not_run_inference(
    config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
    answers: tuple[tuple[str, str | None], ...],
    version: str,
    status: int,
) -> None:
    def unexpected_score(*_args: object) -> dict[str, Any]:
        pytest.fail("An invalid interview must not run the model")

    monkeypatch.setattr(AreaScorer, "score", unexpected_score)
    with TestClient(create_demo_app(config)) as client:
        result = _submit(client, *answers, version=version)
        assert result.status_code == status
        assert "character" not in result.json()


def test_offline_board_does_not_hide_result_or_claim_a_light(
    config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wiring = tmp_path / "wiring.csv"
    wiring.write_text("activity_id,board,pin\n12,B,D8\n7,C,A0\n", encoding="utf-8")
    config = replace(config, led=replace(config.led, backend="arduino", demo_wiring=wiring))
    monkeypatch.setattr(
        demo,
        "get_arduino_connections",
        lambda _runs: ({"A": None, "B": "COM24", "C": "COM6", "D": None}, set()),
    )
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    with TestClient(create_demo_app(config)) as client:
        leds = client.post("/api/demo/led/reconnect").json()
        assert leds["boards"]["B"]["state"] == "offline"
        rejected = client.post("/api/demo/led/identify/B")
        assert rejected.status_code == 409
        session_id = _start(client)
        response = _scene(client, session_id)
        assert response.status_code == 200
        result = response.json()
        assert result["character"]["name"] == "라라상상이"
        assert result["led"]["states"] == {}
        assert result["led"]["unmapped"] == [3]
        cleared = _reset(client, session_id)
        assert cleared["applied"]
        assert cleared["led"]["unmapped"] == []


@pytest.mark.parametrize("replace_owner", [False, True], ids=["reset", "new-owner"])
def test_delayed_score_cannot_save_or_replace_the_scene(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch, replace_owner: bool
) -> None:
    entered, release = Event(), Event()

    def score(self: AreaScorer, text: str) -> dict[str, Any]:
        if text == "첫 면담":
            entered.set()
            assert release.wait(timeout=5)
            return _art_score(self, text)
        if text == "다음 면담":
            return {"areas": [{"area": "신체운동·건강"}, {"area": "의사소통"}]}
        pytest.fail("A stale session must not run the model")

    monkeypatch.setattr(AreaScorer, "score", score)
    with TestClient(create_demo_app(config)) as client, ThreadPoolExecutor(1) as executor:
        first = _start(client)
        future = executor.submit(_scene, client, first, "첫 면담")
        try:
            assert entered.wait(timeout=5)
            if replace_owner:
                second = _start(client)
                result = _scene(client, second, "다음 면담")
                assert result.status_code == 200
                expected_led = result.json()["led"]
                assert expected_led["unmapped"] == [1, 11, 15]
                assert _reset(client, first) == {"applied": False, "led": expected_led}
            else:
                cleared = _reset(client, first)
                assert cleared["applied"]
                expected_led = cleared["led"]
                assert expected_led["unmapped"] == []
        finally:
            release.set()

        assert future.result(timeout=5).status_code == 409
        assert _scene(client, first).status_code == 409
        assert client.get("/api/demo/led").json() == expected_led
        if not replace_owner:
            assert _reset(client, first) == {"applied": True, "led": expected_led}

    database = config.runs_dir / "demo-receipts.sqlite3"
    if replace_owner:
        with closing(sqlite3.connect(database)) as db:
            assert db.execute("SELECT COUNT(*) FROM receipts").fetchone() == (1,)
    else:
        assert not database.exists()


def test_reset_of_pending_replay_wins_against_a_delayed_load(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = Event(), Event()
    load_receipt = demo.ReceiptStore.load

    def load(store: demo.ReceiptStore, code: str) -> SavedReceipt | None:
        saved = load_receipt(store, code)
        entered.set()
        assert release.wait(timeout=5)
        return saved

    monkeypatch.setattr(AreaScorer, "score", _art_score)
    monkeypatch.setattr(demo.ReceiptStore, "load", load)
    with TestClient(create_demo_app(config)) as client, ThreadPoolExecutor(1) as executor:
        result = _scene(client, _start(client))
        assert result.status_code == 200
        owner = _start(client)
        cleared = client.get("/api/demo/led").json()
        assert cleared["unmapped"] == []
        pending = _start(client, "replay")
        future = executor.submit(_replay, client, pending, result.json()["ticket"]["code"])
        try:
            assert entered.wait(timeout=5)
            assert _reset(client, pending) == {"applied": False, "led": cleared}
        finally:
            release.set()
        assert future.result(timeout=5).status_code == 409
        assert client.get("/api/demo/led").json() == cleared
        assert _reset(client, owner)["applied"]


def test_replay_restores_saved_art_layout_and_only_unchanged_routes(
    config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    wiring = tmp_path / "wiring.csv"
    wiring.write_text("activity_id,board,pin\n12,A,D2\n7,B,D8\n", encoding="utf-8")
    config = replace(config, led=replace(config.led, demo_wiring=wiring))
    with TestClient(create_demo_app(config)) as client:
        result = _scene(client, _start(client))
        assert result.status_code == 200
        saved = result.json()

    wiring.write_text("activity_id,board,pin\n12,C,D3\n7,B,D8\n3,A,D2\n", encoding="utf-8")
    data_dir = tmp_path / "data"
    copytree(config.data_dir, data_dir)
    layout_path = data_dir / "floor1_layout.json"
    layout = json.loads(layout_path.read_bytes())
    layout["spots"][0]["x"] += 100
    layout_path.write_text(json.dumps(layout), encoding="utf-8")
    recommendations = data_dir / "demo_recommendations.json"
    activities = json.loads(recommendations.read_bytes())
    activities["activities_by_character"]["07"] = [1, 2]
    recommendations.write_text(json.dumps(activities), encoding="utf-8")
    static = tmp_path / "static"
    copytree(demo.STATIC_DIR / "sangsangi", static / "sangsangi")
    copyfile(static / "sangsangi" / "08.jpg", static / "sangsangi" / "07.jpg")
    monkeypatch.setattr(demo, "STATIC_DIR", static)

    def unexpected_score(*_args: object) -> dict[str, Any]:
        pytest.fail("Replaying a receipt must not run the model")

    applied = []
    apply_scene = demo.ArduinoMap.apply

    def apply(leds: demo.ArduinoMap, states: dict[int, int]) -> None:
        applied.append(states.copy())
        apply_scene(leds, states)

    monkeypatch.setattr(AreaScorer, "score", unexpected_score)
    monkeypatch.setattr(demo.ArduinoMap, "apply", apply)
    config = replace(config, data_dir=data_dir, led=replace(config.led, secondary_state=1))
    with TestClient(create_demo_app(config)) as client:
        session = _start(client, "replay")
        result = _replay(client, session, saved["ticket"]["code"])
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        replayed = result.json()
        for field in ("character", "recommendation", "layout", "ticket"):
            assert replayed[field] == saved[field]
        assert replayed["led_unavailable"] == [3, 12]
        assert applied == [{7: 2}]
        assert _reset(client, session)["applied"]


@pytest.mark.parametrize(
    ("failure", "status"),
    [("malformed", 422), ("unknown", 404), ("expired", 404), ("snapshot", 503), ("sqlite", 503)],
)
def test_rejected_replay_preserves_the_previous_owner_and_scene(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch, failure: str, status: int
) -> None:
    now = 100.0
    receipt_store = demo.ReceiptStore
    monkeypatch.setattr(demo, "ReceiptStore", lambda path: receipt_store(path, clock=lambda: now))
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    with TestClient(create_demo_app(config)) as client:
        owner = _start(client)
        result = _scene(client, owner)
        assert result.status_code == 200
        scene = result.json()
        code = scene["ticket"]["code"]
        database = config.runs_dir / "demo-receipts.sqlite3"
        if failure == "malformed":
            code = f"https://example.invalid/{code}"
        elif failure == "unknown":
            code = code[:-1] + ("B" if code.endswith("A") else "A")
        elif failure == "expired":
            now += 24 * 60 * 60
        elif failure == "snapshot":
            with closing(sqlite3.connect(database)) as db, db:
                malformed = json.dumps({"display": {}, "states": {"1": 1}, "wiring": {}})
                db.execute("UPDATE receipts SET payload = ? WHERE code = ?", (malformed, code))
        elif failure == "sqlite":
            database.unlink()
            database.mkdir()

        pending = _start(client, "replay")
        assert client.get("/api/demo/led").json() == scene["led"]
        rejected = _replay(client, pending, code)
        assert rejected.status_code == status
        assert rejected.headers["cache-control"] == "no-store"
        assert code not in rejected.text
        assert client.get("/api/demo/led").json() == scene["led"]
        assert _reset(client, owner)["applied"]


def test_receipt_write_failure_keeps_interview_result_and_leds(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    (config.runs_dir / "demo-receipts.sqlite3").mkdir(parents=True)
    with TestClient(create_demo_app(config)) as client:
        result = _scene(client, _start(client))
        assert result.status_code == 200
        payload = result.json()
        assert payload["ticket"] is None
        assert payload["character"]["id"] == "07"
        assert payload["led"]["unmapped"] == [3, 7, 12]


def test_duplicate_physical_route_stops_startup(config: AppConfig, tmp_path: Path) -> None:
    wiring = tmp_path / "wiring.csv"
    wiring.write_text("activity_id,board,pin\n1,A,D2\n2,A,D2\n", encoding="utf-8")
    config = replace(config, led=replace(config.led, demo_wiring=wiring))
    with pytest.raises(ValueError, match=r"wiring\.csv:3: unknown or duplicate route"):
        create_demo_app(config)


def test_cross_origin_page_cannot_start_capture(config: AppConfig) -> None:
    with TestClient(create_demo_app(config)) as client:
        response = client.post(
            "/api/demo/voice/start", headers={"Origin": "https://different.example"}
        )
        assert response.status_code == 403
