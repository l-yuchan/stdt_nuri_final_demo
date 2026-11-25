"""One session end to end: text in, type and recommendation out, LEDs told."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nuri_device.config import AppConfig, LedConfig
from nuri_device.hardware.base import HardwareError
from nuri_device.pipeline import Pipeline

ARTS_TEXT = (
    "아이가 색종이를 오려 동물을 만들고 만든 작품을 친구에게 자랑스럽게 설명했어요. "
    "물감을 섞어 새로운 색을 만들며 오래 놀았습니다."
)


def test_session_returns_the_contract_and_lights_the_map(session_pipeline: Pipeline) -> None:
    result = session_pipeline.analyze(ARTS_TEXT, speak=False)

    assert result["schema_version"] == "1.0"
    assert result["scores"]["strongest_area"] == "예술경험"
    assert result["personality"]["key"] == (
        f"{result['scores']['areas'][0]['area']}>{result['scores']['areas'][1]['area']}"
    )
    assert result["personality"]["name"]
    assert result["recommendation"]["primary"]["id"] in session_pipeline.catalog.exhibits
    assert len(result["recommendation"]["secondary"]) == 2

    primary = result["recommendation"]["primary"]["id"]
    assert result["led"]["states"][str(primary)] == 1
    for exhibit in result["recommendation"]["secondary"]:
        assert result["led"]["states"][str(exhibit["id"])] == 2

    assert result["segments"]["count"] >= 1
    assert result["timings_ms"]["total_ms"] > 0
    assert result["backends"]["scorer"].startswith("char_2-5_tfidf")


def test_loop_log_records_the_session(session_pipeline: Pipeline) -> None:
    result = session_pipeline.analyze("아이가 블록으로 높은 탑을 쌓았어요.", speak=False)
    log_path = session_pipeline.config.runs_dir / "sessions.jsonl"
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    last = json.loads(lines[-1])
    assert last["session_id"] == result["session_id"]
    assert last["personality"]["key"] == result["personality"]["key"]


def test_led_commands_are_recorded(session_pipeline: Pipeline, tmp_path: Path) -> None:
    settings = AppConfig(
        runs_dir=tmp_path / "runs",
        data_dir=Path(session_pipeline.config.data_dir),
        ml=session_pipeline.config.ml,
        led=session_pipeline.config.led,
        audio=session_pipeline.config.audio,
        speaker=session_pipeline.config.speaker,
    )
    pipeline = Pipeline.build(settings)
    result = pipeline.analyze(ARTS_TEXT, speak=False)
    rows = [
        json.loads(line)
        for line in (settings.runs_dir / "led-mock.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert rows[-1]["states"][str(result["recommendation"]["primary"]["id"])] == 1


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text_is_rejected(session_pipeline: Pipeline, text: str) -> None:
    with pytest.raises(ValueError, match="empty"):
        session_pipeline.analyze(text, speak=False)


def test_a_dead_led_does_not_discard_the_result(
    session_pipeline: Pipeline, tmp_path: Path
) -> None:
    """The recommendation must survive a board that vanished mid-session."""

    class DeadLed:
        @property
        def name(self) -> str:
            return "dead"

        def apply(self, states: dict[int, int]) -> None:
            del states
            raise HardwareError("no reply to 'C' after 3 attempts")

        def clear(self) -> None:
            raise HardwareError("no reply to 'C' after 3 attempts")

        def status(self) -> dict[str, object]:
            return {"backend": "dead", "states": {}}

    settings = AppConfig(
        runs_dir=tmp_path / "runs",
        data_dir=Path(session_pipeline.config.data_dir),
        ml=session_pipeline.config.ml,
        led=LedConfig(backend="mock"),
        audio=session_pipeline.config.audio,
        speaker=session_pipeline.config.speaker,
    )
    pipeline = Pipeline.build(settings)
    pipeline._hardware.led = DeadLed()
    result = pipeline.analyze("아이가 친구와 역할놀이를 했어요.", speak=False)
    assert result["recommendation"]["primary"]["id"]
    assert any("LED output failed" in note for note in result["notes"])


def test_state_reports_backends_and_bank_size(session_pipeline: Pipeline) -> None:
    state = session_pipeline.state()
    assert state["indicators"]["count"] == 59
    assert state["backends"]["led"] == "mock"
    assert state["led"]["backend"] == "mock"


def test_a_failing_log_does_not_discard_the_result(
    session_pipeline: Pipeline, tmp_path: Path
) -> None:
    """A full disk must not throw away a recommendation the user already saw."""
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    settings = AppConfig(
        runs_dir=blocked,
        data_dir=Path(session_pipeline.config.data_dir),
        ml=session_pipeline.config.ml,
        led=session_pipeline.config.led,
        audio=session_pipeline.config.audio,
        speaker=session_pipeline.config.speaker,
    )
    pipeline = Pipeline.build(settings)
    result = pipeline.analyze("아이가 블록으로 탑을 쌓았어요.", speak=False)
    assert result["recommendation"]["primary"]["id"]
    assert "세션 로그를 기록하지 못했습니다" in result["notes"]
