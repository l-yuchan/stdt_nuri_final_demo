"""Build data/personality_exhibits.json: the 20 ordered area-pair types.

A personality type is the ordered pair (top-1 area, top-2 area) of the probed
area ranking, so 5 x 4 = 20 types exist. Everything here is a provisional
mapping for the prototype: the exhibit titles are real, the pairing rule and
the reason sentences are not. Edit this script and re-run it to change them.
"""

from __future__ import annotations

import json
from pathlib import Path

AREAS: tuple[str, ...] = ("사회관계", "신체운동·건강", "예술경험", "의사소통", "자연탐구")

PREFIX: dict[str, str] = {
    "사회관계": "함께하는",
    "신체운동·건강": "씩씩한",
    "예술경험": "표현하는",
    "의사소통": "이야기하는",
    "자연탐구": "호기심 많은",
}
SUFFIX: dict[str, str] = {
    "사회관계": "친구",
    "신체운동·건강": "모험가",
    "예술경험": "예술가",
    "의사소통": "이야기꾼",
    "자연탐구": "탐구자",
}

# Candidate exhibits per area, most characteristic first. An exhibit may serve
# two areas; the first entry becomes the primary recommendation.
POOLS: dict[str, tuple[int, ...]] = {
    "사회관계": (10, 9, 14, 12),
    "신체운동·건강": (13, 4, 1, 8),
    "예술경험": (7, 3, 12, 1),
    "의사소통": (11, 15, 10, 14),
    "자연탐구": (6, 5, 16, 2),
}

HOOK: dict[str, str] = {
    "사회관계": "친구와 역할을 나누는 놀이",
    "신체운동·건강": "몸을 크게 움직이는 놀이",
    "예술경험": "색과 소리로 표현하는 놀이",
    "의사소통": "이야기를 주고받는 놀이",
    "자연탐구": "직접 만지고 관찰하는 놀이",
}


def titles(data_dir: Path) -> dict[int, str]:
    """Map exhibit number to its real 1F title."""
    payload = json.loads((data_dir / "exhibits.json").read_text(encoding="utf-8"))
    return {int(item["id"]): str(item["title"]) for item in payload["exhibits"]}


def build(data_dir: Path) -> dict[str, object]:
    """Return the whole mapping document."""
    exhibit_titles = titles(data_dir)
    types: list[dict[str, object]] = []
    for first in AREAS:
        for second in (area for area in AREAS if area != first):
            others = [area for area in AREAS if area != first]
            primary = POOLS[first][others.index(second)]
            secondary = [item for item in POOLS[second] if item != primary][:2]
            primary_title = exhibit_titles[primary]
            strength_reason = (
                f"{first} 성향이 가장 크게 보였고, {second} 성향이 뒤따랐어요. "
                f"{primary}번 '{primary_title}'에서 {HOOK[first]}를 시작으로, "
                f"{HOOK[second]}로 이어 가 보세요."
            )
            weakness_reason = (
                f"{first} 영역이 상대적으로 덜 드러났고, {second} 영역이 그다음이었어요. "
                f"{primary}번 '{primary_title}'에서 {HOOK[first]}를 경험해 보세요."
            )
            types.append(
                {
                    "key": f"{first}>{second}",
                    "name": f"{PREFIX[first]} {SUFFIX[second]}",
                    "first_area": first,
                    "second_area": second,
                    "primary_exhibit": primary,
                    "secondary_exhibits": secondary,
                    "reason": strength_reason,
                    "reason_weak": weakness_reason,
                }
            )
    return {
        "schema_version": "1.0",
        "provisional": (
            "성격유형 이름·전시 배정·추천 이유는 모두 프로토타입용 임시 매핑이다. "
            "전시 번호와 제목만 1F 배선 데이터의 실제 값이다."
        ),
        "basis": "strength",
        "type_count": len(types),
        "types": types,
    }


def main() -> None:
    """Write the mapping JSON next to the other data files."""
    data_dir = Path(__file__).resolve().parents[1] / "data"
    document = build(data_dir)
    out = data_dir / "personality_exhibits.json"
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({document['type_count']} types)")


if __name__ == "__main__":
    main()
