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
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from serial.tools import list_ports

from nuri_device.config import AppConfig
from nuri_device.hardware.audio_in import SoundDeviceMicrophone
from nuri_device.hardware.audio_out import SapiSpeaker
from nuri_device.hardware.base import HardwareError
from nuri_device.ml.scorer import AreaScorer
from nuri_device.server import demo, demo_voice
from nuri_device.server.demo import create_demo_app
from nuri_device.server.demo_receipts import ReceiptStore, SavedReceipt
from nuri_device.server.receipt_printer import ReceiptPrinter, ReceiptPrintError


def _local_client(config: AppConfig) -> TestClient:
    return TestClient(
        create_demo_app(config), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    )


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
    with _local_client(config) as client:
        catalog = client.get("/api/demo").json()
        assert catalog["arduino"] is False
        assert catalog.keys().isdisjoint({"layout", "exhibits"})
        assert client.get(endpoint).status_code == 404
        assert client.put(endpoint, json={"assignments": assignments}).status_code == 404
        assert client.get("/api/admin/led").json()["backend"] == "mock"
        assert client.post("/api/admin/led/reconnect").status_code == 200


def test_arduino_demo_exposes_port_assignments(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = replace(config, led=replace(config.led, backend="arduino"))
    port = {"device": "COM3", "description": "USB Serial"}
    monkeypatch.setattr(list_ports, "comports", lambda: [SimpleNamespace(**port)])
    config.runs_dir.mkdir()
    (config.runs_dir / "arduino-ports.json").write_text(
        '{"A":"COM3","B":null,"C":null,"D":null}', encoding="utf-8"
    )
    with _local_client(config) as client:
        assert client.get("/api/demo").json()["arduino"] is True
        response = client.get("/api/demo/arduino-ports")
        assert response.status_code == 200
        assert response.json() == {
            "assignments": {"A": None, "B": None, "C": None, "D": None},
            "ports": [port],
        }


def test_interview_uses_the_shipped_model_and_official_art(config: AppConfig) -> None:
    answer = (
        "상상나라에 가서 아이가 벽에 걸린 그림 앞에서 한참 서 있었습니다.\n"
        '"이거 왜 이렇게 반짝여?" 하고 계속 물어보더니, 손으로 허공에 동그라미를 '
        "그리며 따라 그렸습니다."
    )
    followup = (
        "집에 와서는 색종이를 오려서 같은 모양을 만들고, 테이프로 벽에 붙이면서 "
        '"여기는 노란색이야" 하고 말했습니다.\n'
        "물감을 섞다가 색이 변하는 걸 보고 깜짝 놀라서 저를 불렀습니다."
    )
    with TestClient(create_demo_app(config)) as client:
        result = _submit(
            client,
            ("Q1", answer),
            ("Q2", None),
            ("Q3", followup),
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
        prefix, encoded = payload["character"]["silhouette_url"].split(",", 1)
        assert prefix == "data:image/png;base64"
        assert b64decode(encoded, validate=True) == client.get("/static/silhouettes/15.png").content
        activities = payload["recommendation"]["activities"]
        assert [item["id"] for item in activities] == [7, 10, 9, 3, 12]
        assert activities[0]["title"] == "알록달록 물총 그림"
        assert {item["floor"] for item in activities} == {3}
        assert "layout" not in payload
        assert answer not in result.text
        assert payload["ticket"]["qr_image_url"].startswith("data:image/svg+xml;base64,")
        assert payload["led_unavailable"] == []


def test_full_catalog_routes_by_default_without_an_admin_csv(
    config: AppConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    data_dir = tmp_path / "data"
    copytree(config.data_dir, data_dir)
    config = replace(config, data_dir=data_dir)
    recommendations = data_dir / "demo_recommendations.json"
    activities = json.loads(recommendations.read_bytes())
    activities["activities_by_character"]["07"] = [33, 46, 52, 53, 51]
    recommendations.write_text(json.dumps(activities), encoding="utf-8")

    with _local_client(config) as client:
        result = _scene(client, _start(client))
        assert result.status_code == 200
        payload = result.json()
        assert [
            (item["program_id"], item["floor"], item["title"])
            for item in payload["recommendation"]["activities"]
        ] == [
            ("B1-17", -1, "우주 퀴즈"),
            ("1F-13", 1, "격려 배달원"),
            ("1F-19", 1, "보다 · 작품 ②"),
            ("1F-20", 1, "보다 · 작품 ③"),
            ("1F-18", 1, "다 같이, 안녕!"),
        ]
        code = payload["ticket"]["code"]
        ticket = ReceiptStore(config.runs_dir / "demo-receipts.sqlite3").load(code)
        assert ticket is not None
        assert ticket.wiring == {33: ("C", 11), 46: ("A", 18), 52: ("D", 18), 53: ("D", 19)}
        assert payload["led"]["unmapped"] == [51]
        replayed = _replay(client, _start(client, "replay"), code)
        assert replayed.status_code == 200
        assert replayed.json()["recommendation"] == payload["recommendation"]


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
    with _local_client(config) as client:
        leds = client.post("/api/admin/led/reconnect").json()
        assert leds["boards"]["B"]["state"] == "offline"
        rejected = client.post("/api/admin/led/identify/B")
        assert rejected.status_code == 409
        session_id = _start(client)
        response = _scene(client, session_id)
        assert response.status_code == 200
        result = response.json()
        assert result["character"]["name"] == "라라상상이"
        assert result["led"]["states"] == {}
        assert result["led"]["unmapped"] == [3, 11, 15]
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
    with _local_client(config) as client, ThreadPoolExecutor(1) as executor:
        first = _start(client)
        future = executor.submit(_scene, client, first, "첫 면담")
        try:
            assert entered.wait(timeout=5)
            if replace_owner:
                second = _start(client)
                result = _scene(client, second, "다음 면담")
                assert result.status_code == 200
                expected_led = result.json()["led"]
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
        assert client.get("/api/admin/led").json() == expected_led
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
    with _local_client(config) as client, ThreadPoolExecutor(1) as executor:
        result = _scene(client, _start(client))
        assert result.status_code == 200
        owner = _start(client)
        cleared = client.get("/api/admin/led").json()
        assert cleared["unmapped"] == []
        pending = _start(client, "replay")
        future = executor.submit(_replay, client, pending, result.json()["ticket"]["code"])
        try:
            assert entered.wait(timeout=5)
            assert _reset(client, pending) == {"applied": False, "led": cleared}
        finally:
            release.set()
        assert future.result(timeout=5).status_code == 409
        assert client.get("/api/admin/led").json() == cleared
        assert _reset(client, owner)["applied"]


def test_replay_restores_saved_art_activities_and_only_unchanged_routes(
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
    exhibits_path = data_dir / "demo_exhibits.json"
    exhibits = json.loads(exhibits_path.read_bytes())
    next(item for item in exhibits["exhibits"] if item["id"] == 12)["floor"] = 2
    exhibits_path.write_text(json.dumps(exhibits), encoding="utf-8")
    recommendations = data_dir / "demo_recommendations.json"
    activities = json.loads(recommendations.read_bytes())
    activities["activities_by_character"]["07"] = [1, 2, 4, 5, 6]
    recommendations.write_text(json.dumps(activities), encoding="utf-8")
    static = tmp_path / "static"
    copytree(demo.STATIC_DIR / "sangsangi", static / "sangsangi")
    copytree(demo.STATIC_DIR / "silhouettes", static / "silhouettes")
    copyfile(static / "silhouettes" / "08.png", static / "silhouettes" / "07.png")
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
        for field in ("character", "recommendation", "ticket"):
            assert replayed[field] == saved[field]
        assert replayed["led_unavailable"] == [3, 12]
        assert applied == [{7: 2, 11: 2, 15: 2}]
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
    with _local_client(config) as client:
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
        assert client.get("/api/admin/led").json() == scene["led"]
        rejected = _replay(client, pending, code)
        assert rejected.status_code == status
        assert rejected.headers["cache-control"] == "no-store"
        assert code not in rejected.text
        assert client.get("/api/admin/led").json() == scene["led"]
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
        assert payload["led"]["unmapped"] == []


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


@pytest.fixture
def presence_config(config: AppConfig) -> AppConfig:
    return replace(config, speaker=replace(config.speaker, enabled=True, backend="sapi"))


def test_presence_guides_only_when_idle_after_current_session_ends(
    presence_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    spoken: list[str] = []
    monkeypatch.setattr(SapiSpeaker, "speak", lambda _speaker, text: spoken.append(text))
    with _local_client(presence_config) as client:
        first = _start(client)
        current = _start(client)
        assert not _reset(client, first)["applied"]
        assert client.post("/api/demo/presence").status_code == 204
        assert spoken == []

        assert _reset(client, current)["applied"]
        replay = _start(client, "replay")
        assert client.post("/api/demo/presence").status_code == 204
        assert spoken == []

        assert not _reset(client, replay)["applied"]  # It was pending, not the scene owner.
        response = client.post("/api/demo/presence", headers={"Origin": "http://127.0.0.1"})
        assert response.status_code == 204
        assert response.content == b""
        assert spoken == [
            "시작 버튼을 눌러 아이의 성향과 추천 체험을 검사할 수 있습니다. "
            "티켓의 QR 코드를 인식하면 검사 결과를 확인해볼 수 있어요."
        ]


@pytest.mark.parametrize(
    ("base_url", "peer", "origin"),
    [
        ("http://kiosk.example", "127.0.0.1", None),
        ("http://localhost", "192.0.2.1", None),
        ("http://localhost", "127.0.0.1", "https://different.example"),
    ],
)
def test_presence_is_limited_to_the_local_kiosk(
    presence_config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
    base_url: str,
    peer: str,
    origin: str | None,
) -> None:
    def unexpected_guide(_speaker: SapiSpeaker, _text: str) -> None:
        pytest.fail("An unauthorized client played the guide")

    monkeypatch.setattr(SapiSpeaker, "speak", unexpected_guide)
    with TestClient(
        create_demo_app(presence_config), base_url=base_url, client=(peer, 50000)
    ) as client:
        response = client.post(
            "/api/demo/presence", headers={"Origin": origin} if origin is not None else None
        )
        assert response.status_code == 403


@pytest.mark.parametrize(("backend", "enabled"), [("sapi", False), ("null", True)])
def test_presence_is_silent_when_speech_is_disabled(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch, backend: str, enabled: bool
) -> None:
    def unexpected_guide(_speaker: SapiSpeaker, _text: str) -> None:
        pytest.fail("Silent mode played the guide")

    config = replace(config, speaker=replace(config.speaker, backend=backend, enabled=enabled))
    monkeypatch.setattr(SapiSpeaker, "speak", unexpected_guide)
    with _local_client(config) as client:
        assert client.post("/api/demo/presence").status_code == 204


def test_presence_does_not_overlap_guide_or_recording_and_allows_start(
    presence_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = Event(), Event()
    spoken: list[str] = []
    mic_starts: list[SoundDeviceMicrophone] = []

    def speak(_speaker: SapiSpeaker, text: str) -> None:
        spoken.append(text)
        entered.set()
        assert release.wait(3)

    monkeypatch.setattr(SapiSpeaker, "speak", speak)
    monkeypatch.setattr(demo_voice, "_voice_available", lambda _audio: True)
    monkeypatch.setattr(SoundDeviceMicrophone, "start", lambda mic: mic_starts.append(mic))
    monkeypatch.setattr(SoundDeviceMicrophone, "cancel", lambda _mic: None)
    with _local_client(presence_config) as client, ThreadPoolExecutor(2) as executor:
        pending = executor.submit(client.post, "/api/demo/presence")
        try:
            assert entered.wait(3)
            duplicate = executor.submit(client.post, "/api/demo/presence").result(timeout=2)
            assert duplicate.status_code == 204
            session = executor.submit(_start, client).result(timeout=2)
            blocked = executor.submit(client.post, "/api/demo/voice/start").result(timeout=2)
            assert blocked.status_code == 409
            assert "안내가 끝나면 F2" in blocked.json()["detail"]
            assert not mic_starts
        finally:
            release.set()
        assert pending.result(timeout=3).status_code == 204

        retry = client.post("/api/demo/voice/start")
        assert retry.status_code == 200
        assert len(mic_starts) == 1
        assert _reset(client, session)["applied"]
        assert client.post("/api/demo/presence").status_code == 204
        assert len(spoken) == 1
        assert client.post("/api/demo/voice/cancel", json=retry.json()).status_code == 204


def test_presence_speaker_failure_is_localized_and_allows_retry(
    presence_config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed = False

    def speak(_speaker: SapiSpeaker, _text: str) -> None:
        nonlocal failed
        if not failed:
            failed = True
            raise HardwareError("private diagnostics")

    monkeypatch.setattr(SapiSpeaker, "speak", speak)
    with _local_client(presence_config) as client:
        response = client.post("/api/demo/presence")
        assert response.status_code == 503
        assert response.json()["detail"] == (
            "음성 안내를 재생할 수 없습니다. 스피커를 확인해 주세요."
        )
        assert client.post("/api/demo/presence").status_code == 204


@pytest.fixture
def print_app(config: AppConfig, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setattr(demo, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    config = replace(config, printing=replace(config.printing, queue="Receipt queue"))
    return create_demo_app(config)


def test_print_retries_the_same_saved_snapshot_and_rejects_stale_results(
    print_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    submissions: list[SavedReceipt] = []

    def submit(_printer: ReceiptPrinter, receipt: SavedReceipt) -> int:
        submissions.append(receipt)
        if len(submissions) == 1:
            raise ReceiptPrintError("용지를 확인해 주세요.")
        return 42

    monkeypatch.setattr(ReceiptPrinter, "submit", submit)
    with TestClient(print_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        owner = _start(client)
        original = _scene(client, owner).json()
        assert original["print_queue"] == "Receipt queue"
        action = {"session_id": owner, "code": original["ticket"]["code"]}
        mismatch = dict(action, code="NURI1:" + "A" * 32)
        assert client.post("/api/demo/print", json=mismatch).status_code == 409
        assert not submissions

        failure = client.post("/api/demo/print", json=action)
        assert failure.status_code == 503
        assert failure.json()["detail"] == "용지를 확인해 주세요."
        accepted = client.post("/api/demo/print", json=action)
        assert accepted.status_code == 202
        assert accepted.json() == {"job_id": 42}
        assert [receipt.code for receipt in submissions] == [action["code"]] * 2
        for receipt in submissions:
            assert receipt.display == {key: original[key] for key in receipt.display}

        replay = _start(client, "replay")
        assert _replay(client, replay, action["code"]).status_code == 200
        assert client.post("/api/demo/print", json=action).status_code == 409
        action["session_id"] = replay
        accepted = client.post("/api/demo/print", json=action)
        assert accepted.status_code == 202
        assert submissions[-1] == submissions[0]
        assert _reset(client, replay)["applied"]
        assert client.post("/api/demo/print", json=action).status_code == 409
        assert len(submissions) == 3


def test_print_does_not_spool_a_duplicate_while_the_queue_is_busy(
    print_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = Event(), Event()

    def submit(_printer: ReceiptPrinter, _receipt: SavedReceipt) -> int:
        entered.set()
        assert release.wait(3)
        return 71

    monkeypatch.setattr(ReceiptPrinter, "submit", submit)
    with (
        TestClient(print_app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client,
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        owner = _start(client)
        original = _scene(client, owner).json()
        action = {"session_id": owner, "code": original["ticket"]["code"]}
        pending = executor.submit(client.post, "/api/demo/print", json=action)
        try:
            assert entered.wait(3)
            assert client.post("/api/demo/print", json=action).status_code == 409
            assert _reset(client, owner)["applied"]
        finally:
            release.set()
        assert pending.result(timeout=3).json() == {"job_id": 71}


@pytest.mark.parametrize(
    ("base_url", "peer", "origin"),
    [
        ("http://kiosk.example", "127.0.0.1", None),
        ("http://localhost", "192.0.2.1", None),
        ("http://localhost", "127.0.0.1", "https://different.example"),
    ],
)
def test_print_endpoint_is_limited_to_the_local_kiosk(
    print_app: FastAPI, base_url: str, peer: str, origin: str | None
) -> None:
    with TestClient(print_app, base_url=base_url, client=(peer, 50000)) as client:
        owner = _start(client)
        scene = _scene(client, owner).json()
        if origin is None:
            assert scene["print_queue"] is None
        response = client.post(
            "/api/demo/print",
            json={"session_id": owner, "code": scene["ticket"]["code"]},
            headers={"Origin": origin} if origin is not None else None,
        )
        assert response.status_code == 403


def test_print_without_a_configured_queue_keeps_the_pdf_ticket(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AreaScorer, "score", _art_score)
    app = create_demo_app(config)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        owner = _start(client)
        result = _scene(client, owner).json()
        ticket = result["ticket"]
        assert result["print_queue"] is None
        assert ticket["qr_image_url"].startswith("data:image/svg+xml;base64,")
        response = client.post(
            "/api/demo/print", json={"session_id": owner, "code": ticket["code"]}
        )
        assert response.status_code == 503
