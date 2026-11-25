"""Personality type = ordered (top-1, top-2) area pair, so exactly 20 exist."""

from __future__ import annotations

import itertools

from nuri_device.config import PROJECT_ROOT
from nuri_device.ml.bank import AREAS
from nuri_device.ml.recommend import Catalog

DATA = PROJECT_ROOT / "data"


def _catalog() -> Catalog:
    return Catalog.from_data(DATA)


def test_twenty_ordered_area_pairs() -> None:
    catalog = _catalog()
    assert len(catalog.types) == 20
    expected = {f"{first}>{second}" for first, second in itertools.permutations(AREAS, 2)}
    assert set(catalog.types) == expected


def test_type_names_are_unique_and_areas_match_key() -> None:
    catalog = _catalog()
    assert len({item.name for item in catalog.types.values()}) == 20
    for key, item in catalog.types.items():
        assert key == f"{item.first_area}>{item.second_area}"
        assert item.first_area != item.second_area


def test_every_type_points_at_real_exhibits() -> None:
    catalog = _catalog()
    for item in catalog.types.values():
        assert item.primary_exhibit in catalog.exhibits
        assert len(set(item.secondary_exhibits)) == 2
        assert item.primary_exhibit not in item.secondary_exhibits
        for number in item.secondary_exhibits:
            assert number in catalog.exhibits
        assert item.reason
        assert item.reason_weak


def test_primary_exhibit_belongs_to_one_of_the_two_areas() -> None:
    """The headline exhibit must make sense for the pair it is shown with."""
    catalog = _catalog()
    off = [
        (item.key, catalog.exhibits[item.primary_exhibit].title)
        for item in catalog.types.values()
        if catalog.exhibits[item.primary_exhibit].area
        not in (item.first_area, item.second_area)
    ]
    assert off == []


def test_recommendation_follows_rank_order() -> None:
    catalog = _catalog()
    ranked = [
        {"rank": 1, "area": "예술경험", "probability": 0.5},
        {"rank": 2, "area": "의사소통", "probability": 0.2},
        {"rank": 3, "area": "사회관계", "probability": 0.15},
        {"rank": 4, "area": "자연탐구", "probability": 0.1},
        {"rank": 5, "area": "신체운동·건강", "probability": 0.05},
    ]
    strength = catalog.choose(ranked, "strength")
    weakness = catalog.choose(ranked, "weakness")
    assert strength.key == "예술경험>의사소통"
    assert weakness.key == "신체운동·건강>자연탐구"
    assert "가장 크게 보였고" in strength.reason
    assert "가장 크게 보였고" not in weakness.reason
    assert "덜 드러났고" in weakness.reason


def test_unknown_basis_is_rejected() -> None:
    catalog = _catalog()
    ranked = [
        {"rank": 1, "area": "예술경험", "probability": 0.5},
        {"rank": 2, "area": "의사소통", "probability": 0.2},
    ]
    try:
        catalog.choose(ranked, "fame")
    except ValueError as error:
        assert "basis" in str(error)
    else:  # pragma: no cover
        raise AssertionError("unknown basis must raise")
