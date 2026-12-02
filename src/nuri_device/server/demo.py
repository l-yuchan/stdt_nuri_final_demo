"""Local interview kiosk with speech input and the four-board LED map."""

from __future__ import annotations

import asyncio
import csv
import itertools
import json
import logging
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
from nuri_device.hardware.led_map import ArduinoMap
from nuri_device.ml.bank import AREAS
from nuri_device.ml.scorer import AreaScorer
from nuri_device.server.arduino_ports import arduino_port_router, get_arduino_connections
from nuri_device.server.demo_receipts import ReceiptStore, ReceiptUnavailable, valid_ticket_code
from nuri_device.server.demo_voice import DemoVoice

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from nuri_device.config import AppConfig

STATIC_DIR = Path(__file__).with_name("static")
LOGGER = logging.getLogger(__name__)
BOARD_SLOTS = "ABCD"
UNO_PINS = {f"D{pin}": pin for pin in range(2, 14)} | {f"A{pin}": 14 + pin for pin in range(6)}
LED_REFRESH_SECONDS = 3.0

type SessionKind = Literal["interview", "replay"]


class Question(BaseModel):
    """One fixed question and its on-screen follow-up instruction."""

    id: str
    title: str
    prompt: str


class Interview(BaseModel):
    """The versioned, ordered questions shown by the kiosk."""

    version: str
    intro: str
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


class Replay(SessionAction):
    """Look up a receipt by its offline code."""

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


class Activities(BaseModel):
    """Editable recommendation order, independent of the character assignment."""

    provisional: bool
    activities_by_character: dict[str, list[int]]


class DemoCatalog:
    """Ready-to-display questions, characters, activities and map."""

    def __init__(
        self,
        interview: Interview,
        characters: list[Character],
        activities: Activities,
        exhibits: list[dict[str, Any]],
        layout: dict[str, Any],
    ) -> None:
        """Load and cross-check all references before handling a session."""
        self.interview = interview
        self.question_ids = tuple(question.id for question in interview.questions)
        self.characters = {(item.first_area, item.second_area): item for item in characters}
        self.activities = activities
        self.exhibits = {
            item["id"]: {key: item[key] for key in ("id", "title", "blurb")} for item in exhibits
        }
        self.layout = layout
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
        spots = {spot["id"] for spot in layout["spots"]}
        if len(self.exhibits) != len(exhibits) or spots != self.exhibits.keys():
            raise ValueError("Demo map and exhibit IDs must match")
        for character in characters:
            if not character.artwork_path().is_file():
                raise ValueError(f"Missing artwork for character {character.id}")
            recommended = activities.activities_by_character[character.id]
            if (
                not recommended
                or len(set(recommended)) != len(recommended)
                or not spots.issuperset(recommended)
            ):
                raise ValueError(f"Invalid demo recommendation for character {character.id}")

    @classmethod
    def load(cls, data_dir: Path) -> Self:
        """Read the demo data independently of the one-shot prototype."""
        return cls(
            Interview.model_validate_json((data_dir / "demo_interview.json").read_bytes()),
            TypeAdapter(list[Character]).validate_json((data_dir / "sangsangi.json").read_bytes()),
            Activities.model_validate_json((data_dir / "demo_recommendations.json").read_bytes()),
            json.loads((data_dir / "exhibits.json").read_bytes())["exhibits"],
            json.loads((data_dir / "floor1_layout.json").read_bytes()),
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
        primary, *secondary = self.activities.activities_by_character[character.id]
        artwork = character.artwork_path().read_bytes()
        return {
            "character": {
                **character.model_dump(),
                "image_url": f"data:image/jpeg;base64,{b64encode(artwork).decode('ascii')}",
                "art_version": sha256(artwork).hexdigest(),
            },
            "recommendation": {
                "primary": self.exhibits[primary],
                "secondary": [self.exhibits[activity] for activity in secondary],
                "provisional": self.activities.provisional,
            },
            "layout": self.layout,
        }


def _load_wiring(path: Path | None, activities: dict[int, Any]) -> dict[int, tuple[str, int]]:
    """Load only explicitly verified activity-to-port wiring, never infer a board."""
    if path is None:
        return {}
    wiring: dict[int, tuple[str, int]] = {}
    claimed: set[tuple[str, int]] = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        if rows.fieldnames != ["activity_id", "board", "pin"]:
            raise ValueError(f"{path.name}: expected activity_id,board,pin")
        for row in rows:
            try:
                activity = int(row["activity_id"])
                board = row["board"].strip().upper()
                pin = UNO_PINS[row["pin"].strip().upper()]
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path.name}:{rows.line_num}: invalid route") from error
            route = (board, pin)
            if (
                len(board) != 1
                or board not in BOARD_SLOTS
                or activity not in activities
                or activity in wiring
                or route in claimed
            ):
                raise ValueError(f"{path.name}:{rows.line_num}: unknown or duplicate route")
            wiring[activity] = route
            claimed.add(route)
    return wiring


async def _require_same_origin(request: Request) -> None:
    """Prevent cross-origin pages from starting the microphone or changing LEDs."""
    if request.method not in {"POST", "PUT"}:
        return
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "키오스크 화면에서만 장치를 제어할 수 있습니다.")


def create_demo_app(config: AppConfig) -> FastAPI:
    """Serve the keyboard/voice kiosk and configured real Arduino outputs."""
    catalog = DemoCatalog.load(config.data_dir)
    scorer = AreaScorer(config.ml.model_dir)
    voice = DemoVoice(config)
    wiring = _load_wiring(config.led.demo_wiring, catalog.exhibits)
    leds = ArduinoMap(wiring, config.led)
    arduino = leds.name == "arduino"
    store = ReceiptStore(config.runs_dir / "demo-receipts.sqlite3")
    led_lock = Lock()
    owner: tuple[str, SessionKind | None] | None = None
    pending_replay: str | None = None

    def stale_session() -> HTTPException:
        return HTTPException(409, "이용이 종료되었습니다. 다시 시작해 주세요.")

    def refresh_leds(*, force: bool = False) -> dict[str, Any]:
        with led_lock:
            if arduino:
                try:
                    assigned, visible = get_arduino_connections(config.runs_dir)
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
    if arduino:
        app.include_router(arduino_port_router(config.runs_dir))
    app.include_router(voice.router)

    @app.middleware("http")
    async def no_store_results(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if request.url.path in {"/api/demo/interview", "/api/demo/replay"}:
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

    @app.post("/api/demo/session")
    def start_session(start: SessionStart) -> dict[str, str]:
        nonlocal owner, pending_replay
        session_id = uuid4().hex
        with led_lock:
            if start.kind == "interview":
                owner = (session_id, "interview")
                pending_replay = None
                leds.clear()
            else:
                pending_replay = session_id
        return {"session_id": session_id}

    @app.post("/api/demo/interview")
    def interview(submission: Submission) -> dict[str, Any]:
        with led_lock:
            if owner != (submission.session_id, "interview"):
                raise stale_session()
        scores = scorer.score(catalog.description(submission))
        first, second = scores["areas"][:2]
        try:
            display = catalog.result(first["area"], second["area"])
        except OSError:
            raise HTTPException(503, "결과 그림을 읽을 수 없습니다.") from None
        recommendation = display["recommendation"]
        states = {item["id"]: config.led.secondary_state for item in recommendation["secondary"]}
        states[recommendation["primary"]["id"]] = config.led.primary_state
        with led_lock:
            if owner != (submission.session_id, "interview"):
                raise stale_session()
            try:
                ticket = store.save(display, states, wiring)
            except ReceiptUnavailable:
                LOGGER.warning("Could not save the demo receipt.")
                ticket = None
            leds.apply(states)
            return {
                **display,
                "led": leds.status(),
                "ticket": ticket,
                "led_unavailable": [],
            }

    @app.post("/api/demo/replay")
    def replay(submission: Replay) -> dict[str, Any]:
        nonlocal owner, pending_replay
        with led_lock:
            if pending_replay != submission.session_id:
                raise stale_session()
        if not valid_ticket_code(submission.code):
            raise HTTPException(422, "영수증 QR 형식을 확인해 주세요.")
        try:
            saved = store.load(submission.code)
        except ReceiptUnavailable:
            raise HTTPException(503, "지금은 영수증을 읽을 수 없습니다.") from None
        if saved is None:
            raise HTTPException(404, "영수증을 찾을 수 없거나 보관 시간이 지났습니다.")
        if saved.display.keys() != {"character", "recommendation", "layout"} or not all(
            isinstance(section, dict) for section in saved.display.values()
        ):
            raise HTTPException(503, "지금은 영수증을 읽을 수 없습니다.")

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
            pending_replay = None
            leds.apply(states)
            return {
                **saved.display,
                "led": leds.status(),
                "ticket": saved.ticket,
                "led_unavailable": sorted(unavailable),
            }

    @app.get("/api/demo/led")
    def led_status() -> dict[str, Any]:
        with led_lock:
            return leds.status()

    @app.post("/api/demo/led/reconnect")
    def led_reconnect() -> dict[str, Any]:
        return refresh_leds(force=True)

    @app.post("/api/demo/led/identify/{slot}")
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
        nonlocal owner, pending_replay
        with led_lock:
            if pending_replay == action.session_id:
                pending_replay = None
            applied = owner is not None and owner[0] == action.session_id
            if applied:
                # Keep reset retries valid, but invalidate work from this session.
                owner = (action.session_id, None)
                leds.clear()
            return {"applied": applied, "led": leds.status()}

    return app
