"""The kiosk page and its JSON API, driven through the ASGI app."""

from __future__ import annotations

from fastapi.testclient import TestClient

from nuri_device.pipeline import Pipeline
from nuri_device.server.app import create_app


def _client(pipeline: Pipeline) -> TestClient:
    return TestClient(create_app(pipeline.config, pipeline))


def test_page_and_catalog_are_served(session_pipeline: Pipeline) -> None:
    with _client(session_pipeline) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "누리 가이드" in page.text
        catalog = client.get("/api/catalog").json()
        assert len(catalog["exhibits"]) == 16
        assert catalog["type_count"] == 20
        assert len(catalog["layout"]["spots"]) == 16


def test_analyze_endpoint_returns_the_session(session_pipeline: Pipeline) -> None:
    with _client(session_pipeline) as client:
        response = client.post(
            "/api/analyze",
            json={"text": "아이가 물감으로 큰 그림을 그렸어요. 색을 섞어 새 색을 만들었습니다."},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["personality"]["name"]
        assert str(payload["recommendation"]["primary"]["id"]) in payload["led"]["states"]


def test_blank_text_is_a_client_error(session_pipeline: Pipeline) -> None:
    with _client(session_pipeline) as client:
        response = client.post("/api/analyze", json={"text": "   "})
        assert response.status_code == 400
        assert "empty" in response.json()["detail"]


def test_microphone_disabled_is_reported(session_pipeline: Pipeline) -> None:
    with _client(session_pipeline) as client:
        response = client.post("/api/listen/start")
        assert response.status_code == 409


def test_state_endpoint(session_pipeline: Pipeline) -> None:
    with _client(session_pipeline) as client:
        state = client.get("/api/state").json()
        assert state["indicators"]["count"] == 59
        assert state["backends"]["led"] == "mock"
