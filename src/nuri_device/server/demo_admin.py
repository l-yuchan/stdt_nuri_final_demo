"""Loopback-only hardware setup for the interview kiosk."""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import sys
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nuri_device.config import AppConfig

_LOGGER = logging.getLogger(__name__)
_ADMIN_HTML = Path(__file__).with_name("templates") / "admin.html"
_ADMIN_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
_LOCAL_AUTHORITY = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?")
_LOCAL_CLIENTS = {
    "localhost": {"127.0.0.1", "::1"},
    "127.0.0.1": {"127.0.0.1"},
    "[::1]": {"::1"},
}
_SETTINGS_FILENAME = "device-settings.json"
_QUEUES_ERROR = "Windows 프린터 목록을 불러올 수 없습니다. 인쇄 스풀러를 확인해 주세요."
_UNO_PINS = {f"D{pin}": pin for pin in range(2, 14)} | {
    f"A{pin}": 14 + pin for pin in range(6)
}


class _StrictSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


type _Text = Annotated[str, Field(pattern=r"^[^\x00-\x1f\x7f]*$", max_length=1024)]


class _LedSettings(_StrictSettings):
    backend: Literal["arduino", "mock"]
    demo_wiring: _Text | None


class _AudioSettings(_StrictSettings):
    mic_backend: Literal["sounddevice", "none"]
    input_device: _Text | Annotated[int, Field(ge=0)] | None
    transcriber: Literal["faster_whisper", "whisper_cli", "none"]
    whisper_model: Annotated[_Text, Field(min_length=1)]
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    sample_rate: int = Field(ge=8000, le=192000)
    max_seconds: float = Field(gt=0, le=300, allow_inf_nan=False)


class _PrintSettings(_StrictSettings):
    queue: _Text


class _DeviceSettings(_StrictSettings):
    led: _LedSettings
    audio: _AudioSettings
    printing: _PrintSettings


class _SettingsState(BaseModel):
    active: _DeviceSettings
    saved: _DeviceSettings
    restart_required: bool


class _PrintQueues(BaseModel):
    available: bool
    queues: list[str]


class _SettingsError(ValueError):
    """Invalid settings with an operator-facing message."""


def is_local_kiosk(request: Request) -> bool:
    """Require a literal loopback Host and a matching direct client address."""
    hosts = request.headers.getlist("host")
    authority = _LOCAL_AUTHORITY.fullmatch(hosts[0]) if len(hosts) == 1 else None
    return (
        authority is not None
        and request.client is not None
        and request.client.host in _LOCAL_CLIENTS[authority[1]]
    )


def require_local_admin(request: Request) -> None:
    """Reject nonlocal hardware administration before running the endpoint."""
    if not is_local_kiosk(request):
        _reject(403, "운영자 설정은 이 기기의 localhost에서만 열 수 있습니다.")


def _reject(status_code: int, message: str) -> NoReturn:
    raise HTTPException(status_code, message, headers=_ADMIN_HEADERS)


def load_demo_wiring(
    path: Path | None, activity_ids: Collection[int]
) -> dict[int, tuple[str, int]]:
    """Load verified activity-to-port routes; reject unknown or duplicate routes."""
    if path is None:
        return {}
    wiring: dict[int, tuple[str, int]] = {}
    claimed: set[tuple[str, int]] = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle, strict=True)
        if rows.fieldnames != ["activity_id", "board", "pin"]:
            raise ValueError(f"{path.name}: expected activity_id,board,pin")
        for row in rows:
            try:
                activity = int(row["activity_id"])
                board = row["board"].strip().upper()
                pin = _UNO_PINS[row["pin"].strip().upper()]
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path.name}:{rows.line_num}: invalid route") from error
            route = (board, pin)
            if (
                None in row
                or len(board) != 1
                or board not in "ABCD"
                or activity not in activity_ids
                or activity in wiring
                or route in claimed
            ):
                raise ValueError(f"{path.name}:{rows.line_num}: unknown or duplicate route")
            wiring[activity] = route
            claimed.add(route)
    return wiring


def _project_path(root: Path, value: str) -> Path:
    # Never probe UNC paths, Windows device namespaces or alternate data streams.
    if value.startswith(("\\", "/")) and (
        value.startswith(("//", "\\\\", "/\\", "\\/")) or sys.platform == "win32"
    ):
        raise ValueError("not a local file path")
    path = Path(value)
    if ":" in value[len(path.drive) :] or (path.drive and not path.is_absolute()):
        raise ValueError("not an absolute drive path")
    path = (root / path).resolve()
    if str(path).startswith(("//", "\\\\")):
        raise ValueError("not a local file path")
    return path


def _wiring_path(config: AppConfig, value: str | None) -> Path | None:
    if not value:
        return None
    try:
        path = _project_path(config.root, value)
        if path.suffix.casefold() != ".csv" or not path.is_file():
            raise ValueError("not a CSV file")
    except (OSError, RuntimeError, ValueError) as exc:
        raise _SettingsError("LED 배선 경로는 이 기기에 있는 CSV 파일이어야 합니다.") from exc
    exhibits = json.loads(config.exhibits_path.read_bytes())["exhibits"]
    try:
        load_demo_wiring(path, {item["id"] for item in exhibits})
    except (OSError, ValueError, csv.Error) as exc:
        raise _SettingsError(
            "LED 배선 CSV의 activity_id, board, pin 열과 활동·보드·핀 값을 확인해 주세요."
        ) from exc
    return path


def _model_location(root: Path, value: str) -> str:
    try:
        path = _project_path(root, value)
        if path.is_dir():
            return str(path)
        if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", value):
            return value
    except (OSError, RuntimeError, ValueError) as exc:
        raise _SettingsError(
            "Whisper 모델은 모델 이름 또는 로컬 모델 폴더로 지정해 주세요."
        ) from exc
    raise _SettingsError("Whisper 모델은 모델 이름 또는 존재하는 로컬 모델 폴더여야 합니다.")


def _config_with_settings(config: AppConfig, settings: _DeviceSettings) -> AppConfig:
    audio = settings.audio
    return replace(
        config,
        led=replace(
            config.led,
            backend=settings.led.backend,
            demo_wiring=_wiring_path(config, settings.led.demo_wiring),
        ),
        audio=replace(
            config.audio,
            mic_backend=audio.mic_backend,
            input_device=audio.input_device if audio.input_device != "" else None,
            transcriber=audio.transcriber,
            whisper_model=_model_location(config.root, audio.whisper_model),
            language=audio.language,
            sample_rate=audio.sample_rate,
            max_seconds=audio.max_seconds,
        ),
        printing=replace(config.printing, queue=settings.printing.queue),
    )


def _display_path(path: Path, root: Path) -> str:
    return (path.relative_to(root) if path.is_relative_to(root) else path).as_posix()


def _settings_from_config(config: AppConfig) -> _DeviceSettings:
    led, audio = config.led, config.audio
    model = Path(audio.whisper_model)
    return _DeviceSettings(
        led=_LedSettings(
            backend="arduino" if led.backend == "arduino" else "mock",
            demo_wiring=_display_path(led.demo_wiring, config.root) if led.demo_wiring else None,
        ),
        audio=_AudioSettings(
            mic_backend=audio.mic_backend,
            input_device=audio.input_device,
            transcriber=audio.transcriber,
            whisper_model=_display_path(model, config.root) if model.is_absolute() else str(model),
            language=audio.language,
            sample_rate=audio.sample_rate,
            max_seconds=audio.max_seconds,
        ),
        printing=_PrintSettings(queue=config.printing.queue),
    )


def _read_settings(path: Path) -> _DeviceSettings | None:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    return _DeviceSettings.model_validate_json(raw)


def apply_device_settings(config: AppConfig) -> AppConfig:
    """Apply a validated, run-local overlay without rewriting the boot TOML."""
    path = config.runs_dir / _SETTINGS_FILENAME
    try:
        settings = _read_settings(path)
        return config if settings is None else _config_with_settings(config, settings)
    except (ValidationError, _SettingsError) as exc:
        raise ValueError(f"Invalid kiosk settings in {path}: {exc}") from exc


def _write_settings(path: Path, settings: _DeviceSettings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(settings.model_dump_json().encode("utf-8"))
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _list_print_queues() -> _PrintQueues:
    if sys.platform != "win32":
        return _PrintQueues(available=False, queues=[])
    try:
        import pywintypes
        import win32print
    except (ImportError, OSError) as exc:
        raise OSError(_QUEUES_ERROR) from exc
    try:
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        queues = win32print.EnumPrinters(flags, None, 4)
    except pywintypes.error as exc:
        raise OSError(_QUEUES_ERROR) from exc
    return _PrintQueues(
        available=True, queues=sorted({row["pPrinterName"] for row in queues}, key=str.casefold)
    )


def _queues_or_unavailable() -> _PrintQueues:
    try:
        return _list_print_queues()
    except OSError as exc:
        _LOGGER.warning(_QUEUES_ERROR, exc_info=exc)
        _reject(503, _QUEUES_ERROR)


def admin_router(config: AppConfig, active: AppConfig) -> APIRouter:
    """Expose boot settings and printer discovery to the local operator only."""
    router = APIRouter(dependencies=[Depends(require_local_admin)], include_in_schema=False)
    active_settings = _settings_from_config(active)
    base_settings = active_settings if config is active else _settings_from_config(config)
    path = config.runs_dir / _SETTINGS_FILENAME
    write_lock = Lock()

    def read_saved() -> _DeviceSettings:
        try:
            saved = _read_settings(path)
            return base_settings if saved is None else saved
        except (OSError, ValidationError) as exc:
            _LOGGER.warning("Could not read kiosk settings", exc_info=exc)
            _reject(500, "저장된 장치 설정을 읽을 수 없습니다.")

    def state(saved: _DeviceSettings, response: Response) -> _SettingsState:
        response.headers.update(_ADMIN_HEADERS)
        return _SettingsState(
            active=active_settings, saved=saved, restart_required=saved != active_settings
        )

    @router.get("/admin", response_class=FileResponse)
    def admin_page() -> FileResponse:
        return FileResponse(_ADMIN_HTML, headers=_ADMIN_HEADERS)

    @router.get("/api/admin/settings")
    def get_settings(response: Response) -> _SettingsState:
        return state(read_saved(), response)

    @router.put("/api/admin/settings")
    def put_settings(settings: _DeviceSettings, response: Response) -> _SettingsState:
        try:
            saved = _settings_from_config(_config_with_settings(config, settings))
        except _SettingsError as exc:
            _reject(422, str(exc))
        with write_lock:
            queue = saved.printing.queue
            if (
                queue
                and queue != read_saved().printing.queue
                and queue not in _queues_or_unavailable().queues
            ):
                _reject(422, "Windows에 등록된 프린터 대기열을 선택해 주세요.")
            try:
                _write_settings(path, saved)
            except OSError as exc:
                _LOGGER.warning("Could not save kiosk settings", exc_info=exc)
                _reject(500, "장치 설정을 저장할 수 없습니다.")
        return state(saved, response)

    @router.get("/api/admin/print-queues")
    def get_print_queues(response: Response) -> _PrintQueues:
        response.headers.update(_ADMIN_HEADERS)
        return _queues_or_unavailable()

    return router
