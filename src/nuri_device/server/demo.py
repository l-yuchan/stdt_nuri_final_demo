"""Local interview kiosk with speech input and the four-board LED map."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import sys
from base64 import b64encode
from contextlib import asynccontextmanager, suppress
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, Self
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, TypeAdapter

from nuri_device.hardware.base import HardwareError
from nuri_device.hardware.factory import build_speaker
from nuri_device.hardware.led_map import ArduinoMap
from nuri_device.ml.bank import AREAS
from nuri_device.ml.scorer import AreaScorer
from nuri_device.server.arduino_ports import arduino_port_router, get_arduino_connections
from nuri_device.server.demo_admin import (
    admin_router,
    apply_device_settings,
    is_local_kiosk,
    load_demo_wiring,
    require_local_admin,
)
from nuri_device.server.demo_receipts import ReceiptStore, ReceiptUnavailable, valid_ticket_code
from nuri_device.server.demo_voice import DemoVoice
from nuri_device.server.receipt_printer import ReceiptPrinter, ReceiptPrintError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from nuri_device.config import AppConfig
    from nuri_device.server.demo_receipts import SavedReceipt

STATIC_DIR = Path(__file__).with_name("static")
LOGGER = logging.getLogger(__name__)
BOARD_SLOTS = "ABCD"
LED_REFRESH_SECONDS = 3.0
_PRESENCE_GUIDE = (
    "시작 버튼을 눌러 아이의 성향과 추천 체험을 검사할 수 있습니다. "
    "티켓의 QR 코드를 인식하면 검사 결과를 확인해볼 수 있어요."
)

type SessionKind = Literal["interview", "replay"]


class Question(BaseModel):
    """One interview question and its short prompt."""

    id: str
    title: str
    prompt: str


class Interview(BaseModel):
    """The versioned, ordered questions shown by the kiosk."""

    version: str
    questions: list[Question] = Field(min_length=1)


class Answer(BaseModel):
    """One entered or skipped answer."""

    question_id: str
    text: str | None = Field(max_length=2000)


class SessionStart(BaseModel):
    """Reserve an interview or a QR replay."""

    kind: SessionKind


class SessionAction(BaseModel):
    """An action tied to one server-issued session."""

    session_id: str


class Submission(SessionAction):
    """Answers for an entire interview, scored together."""

    version: str
    answers: list[Answer]


class ReceiptAction(SessionAction):
    """Look up or print a receipt by its offline code."""

    code: str


class Character(BaseModel):
    """Official character for an ordered pair of areas."""

    id: str
    name: str
    first_area: str
    second_area: str

    def artwork_path(self) -> Path:
        """Locate the bundled crop of the official artwork."""
        return STATIC_DIR / "sangsangi" / f"{self.id}.jpg"

    def silhouette_path(self) -> Path:
        """Locate the bundled print silhouette for this character."""
        return STATIC_DIR / "silhouettes" / f"{self.id}.png"


class Activities(BaseModel):
    """Editable recommendation order, independent of the character assignment."""

    activities_by_character: dict[str, list[int]]


class Exhibit(BaseModel):
    """A program and its floor from the exhibition catalog."""

    id: int
    program_id: str
    title: str = Field(min_length=1)
    floor: Literal[-1, 1, 2, 3]


class DemoCatalog:
    """Ready-to-display questions, characters and recommended exhibits."""

    def __init__(
        self,
        interview: Interview,
        characters: list[Character],
        activities: Activities,
        exhibits: list[Exhibit],
    ) -> None:
        """Load and cross-check all references before handling a session."""
        self.interview = interview
        self.question_ids = tuple(question.id for question in interview.questions)
        self.characters = {(item.first_area, item.second_area): item for item in characters}
        self.activities = activities
        self.exhibits = {item.id: item.model_dump() for item in exhibits}
        if len(set(self.question_ids)) != len(self.question_ids):
            raise ValueError("Duplicate demo question ID")
        ids = {item.id for item in characters}
        if (
            len(characters) != 20
            or ids != {f"{number:02}" for number in range(1, 21)}
            or set(self.characters) != set(itertools.permutations(AREAS, 2))
            or len({item.name for item in characters}) != len(characters)
        ):
            raise ValueError("Expected 20 unique official characters for the ordered area pairs")
        if ids != activities.activities_by_character.keys():
            raise ValueError("Missing or unexpected character in demo recommendations")
        if len(self.exhibits) != len(exhibits):
            raise ValueError("Duplicate exhibit ID")
        for character in characters:
            if not character.artwork_path().is_file() or not character.silhouette_path().is_file():
                raise ValueError(f"Missing artwork or silhouette for character {character.id}")
            recommended = activities.activities_by_character[character.id]
            if (
                len(recommended) != 5
                or len(set(recommended)) != 5
                or any(activity not in self.exhibits for activity in recommended)
            ):
                raise ValueError(f"Invalid demo recommendation for character {character.id}")

    @classmethod
    def load(cls, config: AppConfig) -> Self:
        """Read the demo data independently of the one-shot prototype."""
        data_dir = config.data_dir
        return cls(
            Interview.model_validate_json((data_dir / "demo_interview.json").read_bytes()),
            TypeAdapter(list[Character]).validate_json((data_dir / "sangsangi.json").read_bytes()),
            Activities.model_validate_json((data_dir / "demo_recommendations.json").read_bytes()),
            TypeAdapter(list[Exhibit]).validate_python(
                json.loads(config.demo_exhibits_path.read_bytes())["exhibits"]
            ),
        )

    def description(self, submission: Submission) -> str:
        """Join nonempty answers in fixed order without merging sentence boundaries."""
        if submission.version != self.interview.version:
            raise HTTPException(409, "질문이 바뀌었습니다. 화면을 새로고침해 주세요.")
        answers = {answer.question_id: (answer.text or "").strip() for answer in submission.answers}
        if len(submission.answers) != len(self.question_ids) or answers.keys() != set(
            self.question_ids
        ):
            raise HTTPException(422, "모든 질문에 답하거나 건너뛰어 주세요.")
        description = "\n".join(answers[key] for key in self.question_ids if answers[key])
        if not description:
            raise HTTPException(400, "장면을 하나 이상 적어 주세요.")
        return description

    def result(self, first_area: str, second_area: str) -> dict[str, Any]:
        """Return display data only, never the entered answers."""
        character = self.characters[first_area, second_area]
        activities = self.activities.activities_by_character[character.id]
        artwork = character.artwork_path().read_bytes()
        silhouette = character.silhouette_path().read_bytes()
        return {
            "character": {
                **character.model_dump(),
                "image_url": f"data:image/jpeg;base64,{b64encode(artwork).decode('ascii')}",
                "silhouette_url": f"data:image/png;base64,{b64encode(silhouette).decode('ascii')}",
                "art_version": sha256(artwork).hexdigest(),
            },
            "recommendation": {"activities": [self.exhibits[activity] for activity in activities]},
        }


async def _require_same_origin(request: Request) -> None:
    """Prevent a cross-origin page from controlling kiosk hardware."""
    if request.method not in {"POST", "PUT"}:
        return
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "키오스크 화면에서만 장치를 제어할 수 있습니다.")


def create_demo_app(config: AppConfig) -> FastAPI:
    """Serve the keyboard/voice kiosk and configured real Arduino outputs."""
    base_config = config
    config = apply_device_settings(base_config)
    catalog = DemoCatalog.load(config)
    scorer = AreaScorer(config.ml.model_dir)
    voice = DemoVoice(config)
    speaker = build_speaker(config, keep_wav=False)
    wiring = load_demo_wiring(config.demo_wiring_path, catalog.exhibits.keys())
    leds = ArduinoMap(wiring, config.led)
    arduino = leds.name == "arduino"
    port_settings = config.runs_dir / (
        "nano18-ports.json" if config.led.demo_protocol == "nano18" else "arduino-ports.json"
    )
    store = ReceiptStore(config.runs_dir / "demo-receipts.sqlite3")
    print_queue = config.printing.queue.strip()
    printer = ReceiptPrinter(print_queue) if sys.platform == "win32" and print_queue else None
    print_lock = Lock()
    led_lock = Lock()
    owner: tuple[str, SessionKind | None] | None = None
    active_ticket: str | None = None
    pending_replay: str | None = None

    def stale_session() -> HTTPException:
        return HTTPException(409, "이용이 종료되었습니다. 다시 시작해 주세요.")

    def ensure_current_result(action: ReceiptAction) -> None:
        if owner is None or owner[0] != action.session_id or active_ticket != action.code:
            raise stale_session()

    def queue_for(request: Request) -> str | None:
        return print_queue if printer is not None and is_local_kiosk(request) else None

    def load_saved_receipt(code: str) -> SavedReceipt:
        try:
            saved = store.load(code)
        except ReceiptUnavailable:
            raise HTTPException(503, "지금은 영수증을 읽을 수 없습니다.") from None
        if saved is None:
            raise HTTPException(404, "영수증을 찾을 수 없거나 보관 시간이 지났습니다.")
        if saved.display.keys() != {"character", "recommendation"} or not all(
            isinstance(section, dict) for section in saved.display.values()
        ):
            raise HTTPException(503, "지금은 영수증을 읽을 수 없습니다.")
        return saved

    def refresh_leds(*, force: bool = False) -> dict[str, Any]:
        with led_lock:
            if arduino:
                try:
                    assigned, visible = get_arduino_connections(port_settings)
                except HTTPException:
                    leds.refresh(dict.fromkeys(BOARD_SLOTS), set())
                    raise
                leds.refresh(assigned, visible, force=force)
            return leds.status()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()

        async def monitor() -> None:
            previous_error = None
            while not stop.is_set():
                try:
                    await asyncio.to_thread(refresh_leds)
                except HTTPException as error:
                    if error.detail != previous_error:
                        LOGGER.warning("Arduino settings unavailable: %s", error.detail)
                    previous_error = error.detail
                else:
                    previous_error = None
                with suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), LED_REFRESH_SECONDS)

        task = asyncio.create_task(monitor()) if arduino else None
        try:
            yield
        finally:
            stop.set()
            try:
                if task is not None:
                    await task
            finally:
                try:
                    await asyncio.to_thread(leds.close)
                finally:
                    await asyncio.to_thread(voice.close)

    app = FastAPI(
        title="누리 가이드 데모",
        lifespan=lifespan,
        dependencies=[Depends(_require_same_origin)],
    )
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(admin_router(base_config, config))
    if arduino:
        app.include_router(
            arduino_port_router(port_settings),
            dependencies=[Depends(require_local_admin)],
            include_in_schema=False,
        )
    app.include_router(voice.router)

    @app.middleware("http")
    async def no_store_results(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        admin_path = path in {"/admin", "/admin/", "/api/demo/arduino-ports"} or path.startswith(
            "/api/admin/"
        )
        if admin_path:
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        if admin_path or path in {"/api/demo/interview", "/api/demo/replay", "/api/demo/print"}:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def bad_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "입력 형식을 확인해 주세요."})

    @app.get("/", response_class=FileResponse)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "demo.html")

    @app.get("/api/demo")
    def bootstrap() -> dict[str, Any]:
        return {
            "interview": catalog.interview.model_dump(),
            "arduino": arduino,
            "voice": {"available": voice.available, "max_seconds": voice.max_seconds},
        }

    @app.post("/api/demo/presence", status_code=204, response_class=Response)
    def presence(request: Request) -> None:
        if not is_local_kiosk(request):
            raise HTTPException(
                403, "이 기기의 키오스크 화면에서만 음성 안내를 재생할 수 있습니다."
            )
        if speaker.name == "null":
            return
        # Reserve against session start without holding the session lock during playback.
        with led_lock:
            if pending_replay is not None or (owner is not None and owner[1] is not None):
                return
            if not voice.try_begin_guide():
                return

        try:
            speaker.speak(_PRESENCE_GUIDE)
        except (HardwareError, OSError, ImportError):
            LOGGER.warning("Could not play the presence guide.", exc_info=True)
            raise HTTPException(
                503, "음성 안내를 재생할 수 없습니다. 스피커를 확인해 주세요."
            ) from None
        finally:
            voice.end_guide()

    @app.post("/api/demo/session")
    def start_session(start: SessionStart) -> dict[str, str]:
        nonlocal owner, pending_replay, active_ticket
        session_id = uuid4().hex
        with led_lock:
            if start.kind == "interview":
                owner = (session_id, "interview")
                active_ticket = None
                pending_replay = None
                leds.clear()
            else:
                pending_replay = session_id
        return {"session_id": session_id}

    @app.post("/api/demo/interview")
    def interview(submission: Submission, request: Request) -> dict[str, Any]:
        nonlocal active_ticket
        with led_lock:
            if owner != (submission.session_id, "interview"):
                raise stale_session()
        scores = scorer.score(catalog.description(submission))
        first, second = scores["areas"][:2]
        try:
            display = catalog.result(first["area"], second["area"])
        except OSError:
            raise HTTPException(503, "결과 그림을 읽을 수 없습니다.") from None
        primary, *secondary = display["recommendation"]["activities"]
        states = {primary["id"]: config.led.primary_state}
        states.update((item["id"], config.led.secondary_state) for item in secondary)
        with led_lock:
            if owner != (submission.session_id, "interview"):
                raise stale_session()
            try:
                ticket = store.save(display, states, wiring)
            except ReceiptUnavailable:
                LOGGER.warning("Could not save the demo receipt.")
                ticket = None
            active_ticket = ticket["code"] if ticket is not None else None
            leds.apply(states)
            return {
                **display,
                "led": leds.status(),
                "ticket": ticket,
                "print_queue": queue_for(request),
                "led_unavailable": [],
            }

    @app.post("/api/demo/replay")
    def replay(submission: ReceiptAction, request: Request) -> dict[str, Any]:
        nonlocal owner, pending_replay, active_ticket
        with led_lock:
            if pending_replay != submission.session_id:
                raise stale_session()
        if not valid_ticket_code(submission.code):
            raise HTTPException(422, "영수증 QR 형식을 확인해 주세요.")
        saved = load_saved_receipt(submission.code)
        ticket = saved.ticket

        states = {}
        unavailable = []
        for activity, state in saved.states.items():
            if saved.wiring.get(activity) == wiring.get(activity):
                states[activity] = state
            else:
                unavailable.append(activity)
        with led_lock:
            if pending_replay != submission.session_id:
                raise stale_session()
            owner = (submission.session_id, "replay")
            active_ticket = saved.code
            pending_replay = None
            leds.apply(states)
            return {
                **saved.display,
                "led": leds.status(),
                "ticket": ticket,
                "print_queue": queue_for(request),
                "led_unavailable": sorted(unavailable),
            }

    @app.post("/api/demo/print", status_code=202)
    def print_receipt(action: ReceiptAction, request: Request) -> dict[str, int]:
        if not is_local_kiosk(request):
            raise HTTPException(403, "이 노트북의 키오스크 화면에서만 인쇄할 수 있습니다.")
        if printer is None:
            raise HTTPException(
                503, "지정된 Windows 영수증 프린터가 없습니다. PDF 저장을 이용해 주세요."
            )
        if not print_lock.acquire(blocking=False):
            raise HTTPException(
                409, "다른 영수증을 인쇄 큐에 보내는 중입니다. 잠시 뒤 다시 시도해 주세요."
            )
        try:
            with led_lock:
                ensure_current_result(action)
            saved = load_saved_receipt(action.code)
            with led_lock:
                ensure_current_result(action)
            return {"job_id": printer.submit(saved)}
        except ReceiptPrintError as error:
            raise HTTPException(503, str(error)) from error
        finally:
            print_lock.release()

    @app.get("/api/admin/led", dependencies=[Depends(require_local_admin)], include_in_schema=False)
    def led_status() -> dict[str, Any]:
        with led_lock:
            return leds.status()

    @app.post(
        "/api/admin/led/reconnect", dependencies=[Depends(require_local_admin)],
        include_in_schema=False,
    )
    def led_reconnect() -> dict[str, Any]:
        return refresh_leds(force=True)

    @app.post(
        "/api/admin/led/identify/{slot}", dependencies=[Depends(require_local_admin)],
        include_in_schema=False,
    )
    def led_identify(slot: str) -> dict[str, Any]:
        if len(slot) != 1 or slot not in BOARD_SLOTS:
            raise HTTPException(404, "보드 A, B, C, D만 점검할 수 있습니다.")
        with led_lock:
            try:
                leds.identify(slot)
            except HardwareError as error:
                raise HTTPException(409, str(error)) from error
            return leds.status()

    @app.post("/api/demo/reset")
    def reset(action: SessionAction) -> dict[str, Any]:
        nonlocal owner, pending_replay, active_ticket
        with led_lock:
            if pending_replay == action.session_id:
                pending_replay = None
            applied = owner is not None and owner[0] == action.session_id
            if applied:
                # Keep reset retries valid, but invalidate work from this session.
                owner = (action.session_id, None)
                active_ticket = None
                leds.clear()
            return {"applied": applied, "led": leds.status()}

    return app
