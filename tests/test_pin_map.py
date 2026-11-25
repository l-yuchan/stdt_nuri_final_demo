"""The firmware pin header must match the wiring CSV it is generated from."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from nuri_device.config import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "gen_pin_map.py"
HEADER = PROJECT_ROOT / "firmware" / "led_controller" / "include" / "pin_map.h"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_pin_map", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pin_constants_become_avr_expressions() -> None:
    module = _load_script()
    assert module.pin_constant("D2") == "2"
    assert module.pin_constant(" D13 ") == "13"
    assert module.pin_constant("A0") == "A0"


def test_committed_header_matches_csv() -> None:
    module = _load_script()
    rows = module.read_rows()
    assert len(rows) == 16
    expected = module.render(rows, module.hashlib.sha256(module.CSV_PATH.read_bytes()).hexdigest())
    assert HEADER.read_text(encoding="utf-8") == expected


def test_header_pin_order_follows_exhibit_numbers() -> None:
    text = HEADER.read_text(encoding="utf-8")
    pins_block = text.split("EXHIBIT_PINS[EXHIBIT_COUNT] = {", 1)[1].split("};", 1)[0]
    pins = [item.strip() for item in pins_block.strip().split(",")]
    assert pins[:12] == [str(number) for number in range(2, 14)]
    assert pins[12:] == ["A0", "A1", "A2", "A3"]


def test_csv_pins_detail() -> None:
    """Every exhibit has a distinct pin and a 330 ohm series resistor."""
    module = _load_script()
    rows = module.read_rows(Path(module.CSV_PATH))
    assert sorted(int(row["exhibit_number"]) for row in rows) == list(range(1, 17))
    assert len({row["nano_pin"] for row in rows}) == 16
    assert {row["series_resistor_ohm"] for row in rows} == {"330"}
