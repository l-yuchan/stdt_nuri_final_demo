"""Enumerate serial ports and store the demo's Arduino assignments."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, ValidationError
from serial.tools import list_ports

logger = logging.getLogger(__name__)


class _Assignments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    A: str | None
    B: str | None
    C: str | None
    D: str | None


class _ReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignments: _Assignments


class _Port(BaseModel):
    device: str
    description: str


class _PortReservations(_ReservationRequest):
    ports: list[_Port]


class _ReservationRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail="A, B, C, D 슬롯을 모두 보내고 포트 이름 또는 null을 지정해 주세요.",
                ) from exc

        return handle


def _port_key(device: str) -> str:
    return device.upper() if re.fullmatch(r"[Cc][Oo][Mm][0-9]+", device) else device


def _list_ports() -> list[_Port]:
    try:
        return [
            _Port(device=port.device, description=port.description or port.device)
            for port in sorted(list_ports.comports(), key=lambda port: port.device)
        ]
    except OSError as exc:
        logger.exception("Could not enumerate serial ports")
        raise HTTPException(500, "USB 포트 목록을 읽을 수 없습니다.") from exc


def _read_assignments(path: Path) -> _Assignments:
    try:
        return _Assignments.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return _Assignments(A=None, B=None, C=None, D=None)
    except (OSError, ValidationError) as exc:
        logger.exception("Could not read Arduino port reservations")
        raise HTTPException(500, "저장된 아두이노 포트 설정을 읽을 수 없습니다.") from exc


def _save_assignments(path: Path, assignments: _Assignments) -> None:
    temp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
                temp_path = Path(temp.name)
                temp.write(assignments.model_dump_json().encode("utf-8"))
            os.replace(temp_path, path)
            temp_path = None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    except OSError as exc:
        logger.exception("Could not save Arduino port reservations")
        raise HTTPException(500, "아두이노 포트 설정을 저장할 수 없습니다.") from exc


def _validate_assignments(
    requested: _Assignments, previous: _Assignments, ports: list[_Port]
) -> _Assignments:
    available = {_port_key(port.device): port.device for port in ports}
    saved = previous.model_dump()
    updated = requested.model_dump()
    claimed: dict[str, str] = {}
    for slot, device in updated.items():
        if device is None:
            continue
        key = _port_key(device)
        if key in claimed:
            raise HTTPException(
                422, f"같은 포트를 {claimed[key]} 슬롯과 {slot} 슬롯에 동시에 지정할 수 없습니다."
            )
        claimed[key] = slot
        if key in available:
            updated[slot] = available[key]
        elif saved[slot] is not None and _port_key(saved[slot]) == key:
            updated[slot] = saved[slot]
        else:
            raise HTTPException(422, f"{slot} 슬롯의 포트를 현재 USB 목록에서 찾을 수 없습니다.")
    return _Assignments.model_validate(updated)


def get_arduino_connections(runs_dir: Path) -> tuple[dict[str, str | None], set[str]]:
    """Read assigned slots and currently visible ports without opening them."""
    assignments = _read_assignments(runs_dir / "arduino-ports.json").model_dump()
    return assignments, {port.device for port in _list_ports()}


def arduino_port_router(runs_dir: Path) -> APIRouter:
    """Create the demo's USB port reservation API under the given run directory."""
    path = runs_dir / "arduino-ports.json"
    router = APIRouter(route_class=_ReservationRoute)
    update_lock = Lock()

    @router.get("/api/demo/arduino-ports")
    def get_reservations() -> _PortReservations:
        return _PortReservations(assignments=_read_assignments(path), ports=_list_ports())

    @router.put("/api/demo/arduino-ports")
    def set_reservations(request: _ReservationRequest) -> _PortReservations:
        with update_lock:
            previous = _read_assignments(path)
            ports = _list_ports()
            assignments = _validate_assignments(request.assignments, previous, ports)
            _save_assignments(path, assignments)
        return _PortReservations(assignments=assignments, ports=ports)

    return router
