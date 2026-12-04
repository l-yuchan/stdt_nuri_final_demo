"""Local storage for display-only demo receipts and their offline lookup codes."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from base64 import b64encode
from contextlib import closing, contextmanager
from dataclasses import dataclass
from time import time
from typing import TYPE_CHECKING, Any

import qrcode
from qrcode.image.svg import SvgPathFillImage

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

_SCHEMA_VERSION = 3  # Earlier tickets recorded the 3F programs as 1F.
_TTL_SECONDS = 24 * 60 * 60
_CODE_PATTERN = re.compile(r"NURI1:[A-Za-z0-9_-]{32}")
_CREATE_RECEIPTS = """
CREATE TABLE IF NOT EXISTS receipts (
    code TEXT PRIMARY KEY NOT NULL,
    schema_version INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    payload TEXT NOT NULL
)
"""


class ReceiptUnavailable(RuntimeError):
    """The kiosk could not persist or read the receipt."""


@dataclass(frozen=True)
class SavedReceipt:
    """The original display and desired LED scene, independent of today's catalog."""

    display: dict[str, Any]
    states: dict[int, int]
    wiring: dict[int, tuple[str, int]]
    code: str

    @property
    def ticket(self) -> dict[str, str]:
        """Build the browser ticket only when displaying the receipt."""
        return _ticket(self.code)


def valid_ticket_code(code: str) -> bool:
    """Accept only the versioned token, not a URL or stray whitespace."""
    return _CODE_PATTERN.fullmatch(code) is not None


def _ticket(code: str) -> dict[str, str]:
    image = qrcode.make(code, image_factory=SvgPathFillImage)
    encoded = b64encode(image.to_string()).decode("ascii")
    return {"code": code, "qr_image_url": f"data:image/svg+xml;base64,{encoded}"}


def _read_snapshot(payload: str, code: str) -> SavedReceipt:
    try:
        snapshot = json.loads(payload)
        display = snapshot["display"]
        raw_states = snapshot["states"]
        raw_wiring = snapshot["wiring"]
        if not all(isinstance(part, dict) for part in (display, raw_states, raw_wiring)):
            raise ValueError

        states: dict[int, int] = {}
        for activity, state in raw_states.items():
            if type(state) is not int:
                raise ValueError
            states[int(activity)] = state

        wiring: dict[int, tuple[str, int]] = {}
        for activity, route in raw_wiring.items():
            key = int(activity)
            if key not in states or not isinstance(route, list):
                raise ValueError
            board, pin = route
            if not isinstance(board, str) or type(pin) is not int:
                raise ValueError
            wiring[key] = (board, pin)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ReceiptUnavailable("The receipt snapshot is unreadable.") from None

    return SavedReceipt(display, states, wiring, code)


class ReceiptStore:
    """Keep receipts on the kiosk for 24 hours without storing QR images."""

    def __init__(self, path: Path, *, clock: Callable[[], float] = time) -> None:
        """Configure the store without opening the database."""
        self._path = path
        self._clock = clock

    @contextmanager
    def _database(self) -> Iterator[sqlite3.Connection]:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path)) as db, db:
                db.execute(_CREATE_RECEIPTS)
                yield db
        except (OSError, sqlite3.Error):
            raise ReceiptUnavailable("Receipt storage is unavailable.") from None

    def save(
        self,
        display: dict[str, Any],
        states: dict[int, int],
        wiring: dict[int, tuple[str, int]],
    ) -> dict[str, str]:
        """Encode a usable QR before committing the caller's public display snapshot."""
        ticket = _ticket(f"NURI1:{secrets.token_urlsafe(24)}")
        payload = json.dumps(
            {
                "display": display,
                "states": states,
                "wiring": {activity: wiring[activity] for activity in states if activity in wiring},
            },
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        with self._database() as db:
            now = self._clock()
            db.execute("DELETE FROM receipts WHERE expires_at <= ?", (now,))
            db.execute(
                "INSERT INTO receipts (code, schema_version, expires_at, payload) "
                "VALUES (?, ?, ?, ?)",
                (ticket["code"], _SCHEMA_VERSION, now + _TTL_SECONDS, payload),
            )
        return ticket

    def load(self, code: str) -> SavedReceipt | None:
        """Return a known, unexpired receipt without consulting current wiring or results."""
        if not valid_ticket_code(code):
            return None
        with self._database() as db:
            row = db.execute(
                "SELECT payload FROM receipts WHERE code = ? AND schema_version = ? "
                "AND expires_at > ?",
                (code, _SCHEMA_VERSION, self._clock()),
            ).fetchone()
        if row is None:
            return None
        return _read_snapshot(row[0], code)
