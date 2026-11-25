"""LED output that records instead of lighting: demos and tests without a board."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class MockLed:
    """Keeps the last state and appends every command to a JSONL file."""

    def __init__(self, log_path: Path | None = None) -> None:
        self._log_path = log_path
        self._states: dict[int, int] = {}

    @property
    def name(self) -> str:
        return "mock"

    def apply(self, states: dict[int, int]) -> None:
        self._states = {int(key): int(value) for key, value in states.items()}
        self._record("apply", self._states)

    def clear(self) -> None:
        self._states = {}
        self._record("clear", {})

    def status(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "states": {str(key): value for key, value in sorted(self._states.items())},
            "log": str(self._log_path) if self._log_path else None,
        }

    def _record(self, action: str, states: dict[int, int]) -> None:
        if self._log_path is None:
            return
        row = {
            "ts": datetime.now(tz=UTC).isoformat(timespec="seconds"),
            "backend": self.name,
            "action": action,
            "states": {str(key): value for key, value in sorted(states.items())},
        }
        try:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            # The mock log is diagnostic only; a full disk must not stop the map.
            return
