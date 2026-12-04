"""Build the indicator bank from explicitly supplied observation CSVs."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

AREAS: tuple[str, ...] = ("사회관계", "신체운동·건강", "예술경험", "의사소통", "자연탐구")
FIELDS = ("key", "area", "definition")
SOURCE_FIELDS = {"group_id", "label", "item_text"}
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_bank(sources: list[Path]) -> list[tuple[str, str, str]]:
    """Keep one consistent definition and area per nonempty indicator group."""
    indicators: dict[str, tuple[str, str]] = {}
    for path in sources:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not SOURCE_FIELDS.issubset(reader.fieldnames or ()):
                raise ValueError(f"{path}: missing group_id, label or item_text")
            for row in reader:
                definition = (row["item_text"] or "").strip()
                if not definition:
                    continue
                key, area = row["group_id"], row["label"]
                if not (key or "").strip() or area not in AREAS:
                    raise ValueError(f"{path}: invalid indicator at row {reader.line_num}")
                if indicators.setdefault(key, (area, definition)) != (area, definition):
                    raise ValueError(f"{path}: conflicting definition or area for {key}")
    if not indicators:
        raise ValueError("no indicator definitions in the supplied CSVs")
    order = {area: index for index, area in enumerate(AREAS)}
    result = [(key, area, definition) for key, (area, definition) in indicators.items()]
    result.sort(key=lambda item: (order[item[1]], item[0]))
    return result


def main() -> None:
    """Regenerate the bank CSV using the input CSVs supplied by the operator."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "data" / "indicator_bank.csv")
    args = parser.parse_args()

    bank = load_bank(args.sources)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        writer.writerows(bank)
    print(f"wrote {args.out} ({len(bank)} indicators)")


if __name__ == "__main__":
    main()
