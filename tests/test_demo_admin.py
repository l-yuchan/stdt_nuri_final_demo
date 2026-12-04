"""The operator page is local-only; device settings activate on restart."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from nuri_device.config import AppConfig
from nuri_device.server.demo import create_demo_app


def _client(config: AppConfig, host: str = "localhost", peer: str = "127.0.0.1") -> TestClient:
    return TestClient(create_demo_app(config), base_url=f"http://{host}", client=(peer, 50000))


def test_device_settings_are_local_and_activate_after_restart(config: AppConfig) -> None:
    with _client(config) as client:
        page = client.get("/admin")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert "noindex" in page.headers["x-robots-tag"]
        assert client.get("/static/admin.html").status_code == 404

        before = client.get("/api/admin/settings").json()
        assert before["led_wiring"] == "data/demo_led_wiring.csv"
        assert before["led_protocol"] == "nano18"
        assert "demo_wiring" not in before["saved"]["led"]
        draft = before["saved"]
        old_max = before["active"]["audio"]["max_seconds"]
        new_max = old_max + 5
        draft["audio"]["max_seconds"] = new_max
        origin = {"Origin": "https://different.example"}
        assert client.put("/api/admin/settings", json=draft, headers=origin).status_code == 403
        assert client.get("/api/admin/settings").json()["saved"]["audio"]["max_seconds"] == old_max

        saved = client.put("/api/admin/settings", json=draft)
        assert saved.status_code == 200
        assert saved.json()["restart_required"]
        assert client.get("/api/demo").json()["voice"]["max_seconds"] == old_max
        draft["audio"]["max_seconds"] = 0
        assert client.put("/api/admin/settings", json=draft).status_code == 422

    with _client(config) as restarted:
        assert restarted.get("/api/demo").json()["voice"]["max_seconds"] == new_max
        assert not restarted.get("/api/admin/settings").json()["restart_required"]


def test_old_admin_wiring_is_ignored_but_other_settings_survive(config: AppConfig) -> None:
    with _client(config) as client:
        draft = client.get("/api/admin/settings").json()["saved"]
        draft["led"]["demo_wiring"] = "no-longer-present.csv"
        draft["audio"]["max_seconds"] = 42
        assert client.put("/api/admin/settings", json=draft).status_code == 422

    path = config.runs_dir / "device-settings.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(draft), encoding="utf-8")
    with _client(config) as restarted:
        state = restarted.get("/api/admin/settings").json()
        assert state["led_wiring"] == "data/demo_led_wiring.csv"
        assert state["active"]["audio"]["max_seconds"] == 42
        assert not state["restart_required"]
        assert restarted.put("/api/admin/settings", json=state["saved"]).status_code == 200
    assert "demo_wiring" not in json.loads(path.read_bytes())["led"]


@pytest.mark.parametrize(
    ("host", "peer"), [("localhost", "192.0.2.1"), ("foreign.example", "127.0.0.1")]
)
def test_admin_page_and_device_data_are_hidden_from_nonlocal_requests(
    config: AppConfig, host: str, peer: str
) -> None:
    with _client(config, host, peer) as client:
        assert client.get("/").status_code == 200
        for resource in (
            "/admin", "/api/admin/settings", "/api/admin/led", "/api/admin/print-queues",
        ):
            assert client.get(resource).status_code == 403
        assert client.post("/api/admin/led/reconnect").status_code == 403
