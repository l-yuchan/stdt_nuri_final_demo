"""One session: text in, recommendation out, LEDs and speech as side effects.

The order matches the loop the course asks for — Sense (speech), Learn
(extraction + scoring), Decide (type and exhibit), Act (LED, screen, speech),
Measure (the JSONL row). Every stage records its latency, and a failing output
device is reported instead of aborting the analysis.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nuri_mvp.text import split_observations

from nuri_device.config import AppConfig, load_config
from nuri_device.hardware import Hardware, HardwareError, build_hardware
from nuri_device.ml import AreaScorer, Catalog, Exhibit, IndicatorBank, IndicatorExtractor

LOGGER = logging.getLogger(__name__)
SCHEMA_VERSION = "1.0"


class Pipeline:
    """Wires the models to the outputs for one kiosk session."""

    def __init__(
        self,
        config: AppConfig,
        hardware: Hardware,
        bank: IndicatorBank,
        extractor: IndicatorExtractor,
        scorer: AreaScorer,
        catalog: Catalog,
    ) -> None:
        """Hold already-built models and outputs for one session at a time."""
        self._config = config
        self._hardware = hardware
        self._bank = bank
        self._extractor = extractor
        self._scorer = scorer
        self._catalog = catalog
        self._last: dict[str, Any] | None = None

    @classmethod
    def build(cls, config: AppConfig | None = None) -> Pipeline:
        """Load data, models and hardware from config."""
        settings = config or load_config()
        bank = IndicatorBank.from_csv(settings.bank_path)
        extractor = IndicatorExtractor(
            bank,
            backend=settings.ml.extractor,
            top_k=settings.ml.link_top_k,
        )
        extractor.warm_up()
        return cls(
            config=settings,
            hardware=build_hardware(settings),
            bank=bank,
            extractor=extractor,
            scorer=AreaScorer(settings.ml.model_dir),
            catalog=Catalog.from_data(settings.data_dir),
        )

    @property
    def config(self) -> AppConfig:
        """Settings this pipeline was built from."""
        return self._config

    @property
    def hardware(self) -> Hardware:
        """Selected LED, microphone, transcriber and speaker."""
        return self._hardware

    @property
    def catalog(self) -> Catalog:
        """Exhibits, map spots and the 20-type mapping."""
        return self._catalog

    @property
    def last(self) -> dict[str, Any] | None:
        """Result of the most recent session, if any."""
        return self._last

    def analyze(
        self, text: str, *, source: str = "text", speak: bool | None = None
    ) -> dict[str, Any]:
        """Run one full loop for one description."""
        cleaned = " ".join(text.split())
        if not cleaned:
            message = "input text is empty"
            raise ValueError(message)
        notes = list(self._hardware.notes)
        timings: dict[str, float] = {}
        started = time.perf_counter()

        sentences = list(split_observations(cleaned)) or [cleaned]
        step = time.perf_counter()
        links = self._extractor.link(sentences)
        timings["extract_ms"] = round((time.perf_counter() - step) * 1000, 1)

        step = time.perf_counter()
        scores = self._scorer.score(cleaned)
        timings["score_ms"] = round((time.perf_counter() - step) * 1000, 1)

        personality = self._catalog.choose(scores["areas"], self._config.ml.basis)
        primary = self._catalog.exhibits[personality.primary_exhibit]
        secondary = [self._catalog.exhibits[number] for number in personality.secondary_exhibits]

        states = {primary.id: self._config.led.primary_state}
        for exhibit in secondary:
            states[exhibit.id] = self._config.led.secondary_state
        step = time.perf_counter()
        try:
            self._hardware.led.apply(states)
        except HardwareError as error:
            notes.append(f"LED output failed: {error}")
        timings["led_ms"] = round((time.perf_counter() - step) * 1000, 1)

        spoken_text = (
            f"{personality.name}입니다. 추천 전시는 {primary.id}번, {primary.title}입니다."
        )
        should_speak = self._config.speaker.enabled if speak is None else speak
        audio_path: Path | None = None
        step = time.perf_counter()
        if should_speak:
            try:
                audio_path = self._hardware.speaker.speak(spoken_text)
            except HardwareError as error:
                notes.append(f"speech output failed: {error}")
        timings["speak_ms"] = round((time.perf_counter() - step) * 1000, 1)
        timings["total_ms"] = round((time.perf_counter() - started) * 1000, 1)

        result: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "session_id": (
                f"{datetime.now(tz=UTC).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
            ),
            "source": source,
            "text": cleaned,
            "segments": {"count": len(sentences), "sentences": sentences},
            "evidence": [
                {
                    "sentence": link.sentence,
                    "key": link.key,
                    "area": link.area,
                    "definition": link.definition,
                    "score": link.score,
                }
                for link in links
            ],
            "linker": {"backend": self._extractor.name, "min_score": self._extractor.min_score},
            "scores": scores,
            "personality": {
                "key": personality.key,
                "name": personality.name,
                "first_area": personality.first_area,
                "second_area": personality.second_area,
                "reason": personality.reason,
                "basis": self._config.ml.basis,
            },
            "recommendation": {
                "primary": _exhibit_payload(primary),
                "secondary": [_exhibit_payload(exhibit) for exhibit in secondary],
            },
            "led": {
                "backend": self._hardware.led.name,
                "states": {str(key): value for key, value in states.items()},
            },
            "speech": {
                "text": spoken_text,
                "enabled": should_speak,
                "audio": str(audio_path) if audio_path else None,
            },
            "backends": {
                "extractor": self._extractor.name,
                "scorer": self._scorer.name,
                "led": self._hardware.led.name,
                "speaker": self._hardware.speaker.name,
                "microphone": (
                    self._hardware.microphone.name if self._hardware.microphone else "none"
                ),
                "transcriber": self._hardware.transcriber.name,
            },
            "timings_ms": timings,
            "notes": notes,
        }
        self._log(result)
        self._last = result
        return result

    def clear(self) -> None:
        """Turn the map LEDs off."""
        try:
            self._hardware.led.clear()
        except HardwareError as error:
            LOGGER.warning("clear failed: %s", error)

    def state(self) -> dict[str, Any]:
        """Snapshot for ``/api/state``."""
        return {
            "led": self._hardware.led.status(),
            "backends": {
                "extractor": self._extractor.name,
                "scorer": self._scorer.name,
                "led": self._hardware.led.name,
                "speaker": self._hardware.speaker.name,
                "microphone": (
                    self._hardware.microphone.name if self._hardware.microphone else "none"
                ),
                "transcriber": self._hardware.transcriber.name,
            },
            "indicators": {"count": len(self._bank), "per_area": self._bank.per_area_count()},
            "notes": list(self._hardware.notes),
            "last_session": self._last["session_id"] if self._last else None,
        }

    def _log(self, result: dict[str, Any]) -> None:
        path = self._config.runs_dir / "sessions.jsonl"
        row = {"ts": datetime.now(tz=UTC).isoformat(timespec="seconds"), **result}
        try:
            self._config.runs_dir.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as error:
            # A full disk must not throw away a recommendation the user already
            # heard and saw; the missing log line is reported instead.
            LOGGER.warning("could not write %s: %s", path, error)
            result.setdefault("notes", []).append("세션 로그를 기록하지 못했습니다")


def _exhibit_payload(exhibit: Exhibit) -> dict[str, Any]:
    return {
        "id": exhibit.id,
        "title": exhibit.title,
        "area": exhibit.area,
        "blurb": exhibit.blurb,
    }


def analyze_text(text: str, config: AppConfig | None = None) -> dict[str, Any]:
    """Build a pipeline and analyze one text, for the CLI and tests."""
    return Pipeline.build(config).analyze(text)
