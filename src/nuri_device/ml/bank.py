"""The candidate indicator bank.

One row per indicator definition: this is what the extractor ranks an
observation sentence against. The CSV is produced by
``scripts/build_indicator_bank.py`` from the nuri-share experiment data, so the
runtime needs neither that repository nor its dependencies.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Final

AREAS: Final[tuple[str, ...]] = ("사회관계", "신체운동·건강", "예술경험", "의사소통", "자연탐구")


@dataclass(frozen=True, slots=True)
class Indicator:
    """One Nuri indicator definition and the area it belongs to."""

    key: str
    area: str
    definition: str


class IndicatorBank:
    """Immutable, ordered candidate list shared by every extractor backend."""

    def __init__(self, indicators: tuple[Indicator, ...]) -> None:
        """Wrap an ordered candidate list, rejecting an empty one."""
        if not indicators:
            message = "indicator bank is empty"
            raise ValueError(message)
        self._indicators = indicators

    @classmethod
    def from_csv(cls, path: Path) -> IndicatorBank:
        """Read ``data/indicator_bank.csv``."""
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = {"key", "area", "definition"} - set(reader.fieldnames or ())
            if missing:
                message = f"{path.name}: missing columns {sorted(missing)}"
                raise ValueError(message)
            indicators = tuple(
                Indicator(
                    key=row["key"].strip(),
                    area=row["area"].strip(),
                    definition=row["definition"].strip(),
                )
                for row in reader
            )
        return cls(indicators)

    def __len__(self) -> int:
        """Return the number of candidate indicators."""
        return len(self._indicators)

    @property
    def indicators(self) -> tuple[Indicator, ...]:
        """Every indicator in candidate order."""
        return self._indicators

    @property
    def definitions(self) -> tuple[str, ...]:
        """Definition texts in candidate order."""
        return tuple(item.definition for item in self._indicators)

    @property
    def areas(self) -> tuple[str, ...]:
        """Area label per candidate, same order as :attr:`indicators`."""
        return tuple(item.area for item in self._indicators)

    def per_area_count(self) -> dict[str, int]:
        """Count indicators per area, in canonical area order."""
        counts = {area: 0 for area in AREAS}
        for item in self._indicators:
            counts[item.area] = counts.get(item.area, 0) + 1
        return counts
