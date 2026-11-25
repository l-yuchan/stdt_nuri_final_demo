"""The kiosk page and its JSON API."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from nuri_device.config import load_config
from nuri_device.hardware.base import HardwareError
from nuri_device.pipeline import Pipeline

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from nuri_device.config import AppConfig

LOGGER = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).with_name("static")


class AnalyzeRequest(BaseModel):
    """Body of ``POST /api/analyze``."""

    text: str = Field(min_length=1)
    speak: bool | None = None


def create_app(config: AppConfig | None = None, pipeline: Pipeline | None = None) -> FastAPI:
    """Build the ASGI app; tests may inject a prepared pipeline."""
    settings = config or load_config()
    engine = pipeline or Pipeline.build(settings)
    session_lock = threading.Lock()
    listening = {"active": False}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        LOGGER.info(
            "nuri-device ready: led=%s speaker=%s",
            engine.hardware.led.name,
            engine.hardware.speaker.name,
        )
        try:
            yield
        finally:
            engine.clear()
            close = getattr(engine.hardware.led, "close", None)
            if callable(close):
                close()

    app = FastAPI(title="누리 가이드", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/catalog")
    def catalog() -> dict[str, Any]:
        payload = engine.catalog.payload()
        payload["notes"] = list(engine.hardware.notes)
        return payload

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return engine.state()

    @app.post("/api/analyze")
    def analyze(request: AnalyzeRequest) -> dict[str, Any]:
        with session_lock:
            try:
                return engine.analyze(request.text, source="text", speak=request.speak)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            except HardwareError as error:
                raise HTTPException(status_code=503, detail=str(error)) from error

    @app.post("/api/listen/start")
    def listen_start() -> dict[str, Any]:
        microphone = engine.hardware.microphone
        if microphone is None:
            raise HTTPException(status_code=409, detail="microphone is disabled in config")
        with session_lock:
            if listening["active"]:
                raise HTTPException(status_code=409, detail="already recording")
            try:
                microphone.start()
            except HardwareError as error:
                raise HTTPException(status_code=503, detail=str(error)) from error
            listening["active"] = True
        return {"status": "recording"}

    @app.post("/api/listen/stop")
    def listen_stop(speak: bool | None = None) -> dict[str, Any]:
        microphone = engine.hardware.microphone
        if microphone is None:
            raise HTTPException(status_code=409, detail="microphone is disabled in config")
        with session_lock:
            if not listening["active"]:
                raise HTTPException(status_code=409, detail="not recording")
            listening["active"] = False
            try:
                wav_path = microphone.stop()
                transcript = engine.hardware.transcriber.transcribe(wav_path)
                result = engine.analyze(transcript, source="voice", speak=speak)
            except HardwareError as error:
                raise HTTPException(status_code=503, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        result["audio"] = str(wav_path)
        return result

    @app.post("/api/led/clear")
    def led_clear() -> dict[str, Any]:
        engine.clear()
        return engine.hardware.led.status()

    return app
