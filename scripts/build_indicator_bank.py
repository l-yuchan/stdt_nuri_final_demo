"""Build data/indicator_bank.csv from the nuri-share experiment data.

The candidate set is the 59 KICCE indicator definitions the linking experiment
ranked (48 training + 11 validation definitions). We reuse nuri-share's own
loaders so the bank keeps exactly the rules that produced those numbers; the
runtime then reads only the CSV and has no dependency on that repository.

Usage:
    python scripts/build_indicator_bank.py [--share-dir ../nuri-share]
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

AREAS: tuple[str, ...] = ("사회관계", "신체운동·건강", "예술경험", "의사소통", "자연탐구")
FIELDS = ("key", "area", "definition")


def load_bank(share_dir: Path) -> list[dict[str, str]]:
    """Import nuri-share's linkers and collapse both splits into one bank."""
    sys.path.insert(0, str(share_dir))
    from indicator_task import build_bank, read_observations

    rows = (
        *read_observations(share_dir / "data" / "train.csv"),
        *read_observations(share_dir / "data" / "val.csv"),
    )
    bank = build_bank(rows, "all")
    return [
        {"key": item.key, "area": item.area, "definition": item.definition} for item in bank
    ]


def main() -> None:
    """Regenerate the bank CSV from the sibling nuri-share checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--share-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "nuri-share",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    bank = load_bank(args.share_dir)
    area_order = {area: index for index, area in enumerate(AREAS)}
    bank.sort(key=lambda item: (area_order[item["area"]], item["key"]))

    out = args.out or Path(__file__).resolve().parents[1] / "data" / "indicator_bank.csv"
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(bank)
    counts = {area: sum(1 for item in bank if item["area"] == area) for area in AREAS}
    print(f"wrote {out} ({len(bank)} indicators) {counts}")


if __name__ == "__main__":
    main()
