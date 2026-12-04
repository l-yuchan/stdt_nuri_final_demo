"""The kiosk's local ticket storage and offline QR images."""

from __future__ import annotations

import json
import sqlite3
from base64 import b64decode
from contextlib import closing
from pathlib import Path

import pytest

from nuri_device.server.demo_receipts import ReceiptStore, ReceiptUnavailable, valid_ticket_code


def test_receipt_survives_reopen_without_current_catalog_or_wiring(tmp_path: Path) -> None:
    path = tmp_path / "runs" / "receipts.sqlite3"
    display = {
        "character": {"id": "15", "name": "루루상상이"},
        "recommendation": {"activities": [{"id": 7, "title": "알록달록 물총 그림", "floor": 1}]},
    }
    states = {7: 1, 9: 2}
    wiring = {7: ("A", 2), 99: ("C", 12)}
    ticket = ReceiptStore(path).save(display, states, wiring)

    assert valid_ticket_code(ticket["code"])
    prefix, svg = ticket["qr_image_url"].split(",", 1)
    assert prefix == "data:image/svg+xml;base64"
    qr = b64decode(svg, validate=True)
    assert qr.startswith(b"<svg ")
    assert b'fill="white"' in qr

    with closing(sqlite3.connect(path)) as db:
        code, version, payload = db.execute(
            "SELECT code, schema_version, payload FROM receipts"
        ).fetchone()
    assert code == ticket["code"]
    assert version == 3
    assert json.loads(payload) == {
        "display": display,
        "states": {"7": 1, "9": 2},
        "wiring": {"7": ["A", 2]},
    }

    wiring[7] = ("B", 11)
    wiring[9] = ("D", 3)
    saved = ReceiptStore(path).load(ticket["code"])
    assert saved is not None
    assert saved.display == display
    assert saved.states == states
    assert saved.wiring == {7: ("A", 2)}
    assert saved.ticket == ticket


def test_unknown_and_expired_receipts_are_not_replayed(tmp_path: Path) -> None:
    now = 1_000.0
    store = ReceiptStore(tmp_path / "receipts.sqlite3", clock=lambda: now)
    assert store.load("NURI1:" + "A" * 32) is None
    ticket = store.save({}, {}, {})

    now += 24 * 60 * 60 - 0.5
    assert store.load(ticket["code"]) is not None
    now += 0.5
    assert store.load(ticket["code"]) is None


@pytest.mark.parametrize("version", [1, 2])
def test_ticket_from_before_the_actual_floor_catalog_is_not_replayed(
    tmp_path: Path, version: int
) -> None:
    path = tmp_path / "receipts.sqlite3"
    store = ReceiptStore(path)
    activities = [{"id": 7, "title": "알록달록 물총 그림", "floor": 1}]
    ticket = store.save({"recommendation": {"activities": activities}}, {}, {})
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE receipts SET schema_version = ? WHERE code = ?", (version, ticket["code"])
        )
    assert store.load(ticket["code"]) is None


@pytest.mark.parametrize(
    "code",
    [
        "NURI2:" + "A" * 32,
        "NURI1:" + "A" * 31,
        "NURI1:" + "A" * 33,
        "NURI1:" + "A" * 31 + "=",
        "NURI1:" + "A" * 32 + "\n",
        "https://localhost/NURI1:" + "A" * 32,
    ],
)
def test_invalid_codes_are_rejected_without_opening_database(tmp_path: Path, code: str) -> None:
    path = tmp_path / "receipts.sqlite3"
    store = ReceiptStore(path)
    assert not valid_ticket_code(code)
    assert store.load(code) is None
    assert not path.exists()


def test_inaccessible_database_is_a_receipt_error(tmp_path: Path) -> None:
    path = tmp_path / "receipts.sqlite3"
    path.mkdir()
    store = ReceiptStore(path)

    with pytest.raises(ReceiptUnavailable, match="Receipt storage is unavailable"):
        store.save({}, {}, {})
    with pytest.raises(ReceiptUnavailable, match="Receipt storage is unavailable"):
        store.load("NURI1:" + "A" * 32)


def test_unreadable_snapshot_does_not_expose_stored_contents(tmp_path: Path) -> None:
    path = tmp_path / "receipts.sqlite3"
    store = ReceiptStore(path)
    code = store.save({}, {}, {})["code"]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE receipts SET payload = ? WHERE code = ?", ("private marker", code))

    with pytest.raises(ReceiptUnavailable) as error:
        store.load(code)
    assert "private marker" not in str(error.value)
    assert code not in str(error.value)
