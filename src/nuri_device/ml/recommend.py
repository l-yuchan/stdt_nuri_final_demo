"""Turn the area ranking into a personality type and an exhibit suggestion.

A type is the ordered pair (top-1 area, top-2 area), so the five Nuri areas
give 5 x 4 = 20 types. The names, the exhibit assignment and the reason
sentences in ``data/personality_exhibits.json`` are provisional prototype
data; only the exhibit numbers and titles come from the 1F wiring record.

With ``basis = "weakness"`` the same 20-entry table is read from the other end
of the ranking (5th and 4th area), which is the recommendation direction the
project still has not decided.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Exhibit:
    """One 1F exhibit with the provisional tags the prototype needs."""

    id: int
    title: str
    area: str
    blurb: str
    pin: str


@dataclass(frozen=True, slots=True)
class Spot:
    """A point on the schematic floor map."""

    id: int
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class PersonalityType:
    """One of the 20 ordered area-pair types."""

    key: str
    name: str
    first_area: str
    second_area: str
    primary_exhibit: int
    secondary_exhibits: tuple[int, ...]
    reason: str
    reason_weak: str = ""


class Catalog:
    """Exhibits, map spots, and the 20-type mapping, loaded once."""

    def __init__(
        self,
        exhibits: dict[int, Exhibit],
        spots: tuple[Spot, ...],
        types: dict[str, PersonalityType],
        layout: dict[str, Any],
    ) -> None:
        """Hold the already-loaded catalogue parts."""
        self._exhibits = exhibits
        self._spots = spots
        self._types = types
        self._layout = layout

    @classmethod
    def from_data(cls, data_dir: Path) -> Catalog:
        """Read exhibits, layout, wiring and the personality table."""
        exhibits_payload = json.loads((data_dir / "exhibits.json").read_text(encoding="utf-8"))
        layout = json.loads((data_dir / "floor1_layout.json").read_text(encoding="utf-8"))
        types_payload = json.loads(
            (data_dir / "personality_exhibits.json").read_text(encoding="utf-8")
        )
        pins = _read_pins(data_dir / "floor1_leds.csv")
        exhibits = {
            int(item["id"]): Exhibit(
                id=int(item["id"]),
                title=str(item["title"]),
                area=str(item["area"]),
                blurb=str(item["blurb"]),
                pin=pins[int(item["id"])],
            )
            for item in exhibits_payload["exhibits"]
        }
        spots = tuple(
            Spot(id=int(item["id"]), x=float(item["x"]), y=float(item["y"]))
            for item in layout["spots"]
        )
        types = {
            str(item["key"]): PersonalityType(
                key=str(item["key"]),
                name=str(item["name"]),
                first_area=str(item["first_area"]),
                second_area=str(item["second_area"]),
                primary_exhibit=int(item["primary_exhibit"]),
                secondary_exhibits=tuple(int(value) for value in item["secondary_exhibits"]),
                reason=str(item["reason"]),
                reason_weak=str(item.get("reason_weak", "")),
            )
            for item in types_payload["types"]
        }
        return cls(exhibits=exhibits, spots=spots, types=types, layout=layout)

    @property
    def exhibits(self) -> dict[int, Exhibit]:
        """Exhibits keyed by exhibit number."""
        return self._exhibits

    @property
    def spots(self) -> tuple[Spot, ...]:
        """Schematic map points."""
        return self._spots

    @property
    def types(self) -> dict[str, PersonalityType]:
        """The 20 types keyed by ``first>second``."""
        return self._types

    def choose(
        self, ranked_areas: list[dict[str, Any]], basis: str = "strength"
    ) -> PersonalityType:
        """Pick the type for an ordered area ranking.

        ``ranked_areas`` is ``nuri-mvp``'s ``areas`` list: rank 1 first.
        """
        if len(ranked_areas) < 2:
            message = "need at least two ranked areas to pick a type"
            raise ValueError(message)
        if basis not in {"strength", "weakness"}:
            message = f"unknown recommendation basis {basis!r}"
            raise ValueError(message)
        first = ranked_areas[0]["area"] if basis == "strength" else ranked_areas[-1]["area"]
        second = ranked_areas[1]["area"] if basis == "strength" else ranked_areas[-2]["area"]
        key = f"{first}>{second}"
        if key not in self._types:
            message = f"no personality type for {key}"
            raise KeyError(message)
        chosen = self._types[key]
        if basis == "weakness" and chosen.reason_weak:
            return replace(chosen, reason=chosen.reason_weak)
        return chosen

    def payload(self) -> dict[str, Any]:
        """Return the catalogue the browseable map needs, without analysis."""
        return {
            "exhibits": [
                {
                    "id": exhibit.id,
                    "title": exhibit.title,
                    "area": exhibit.area,
                    "blurb": exhibit.blurb,
                    "pin": exhibit.pin,
                }
                for exhibit in self._exhibits.values()
            ],
            "layout": self._layout,
            "type_count": len(self._types),
        }


def _read_pins(path: Path) -> dict[int, str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {
            int(row["exhibit_number"]): row["nano_pin"].strip()
            for row in csv.DictReader(handle)
        }
