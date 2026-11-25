"""The indicator bank is the candidate set every extractor ranks against."""

from __future__ import annotations

from nuri_device.config import PROJECT_ROOT
from nuri_device.ml.bank import AREAS, IndicatorBank


def test_bank_has_all_fiftynine_definitions() -> None:
    bank = IndicatorBank.from_csv(PROJECT_ROOT / "data" / "indicator_bank.csv")
    assert len(bank) == 59
    assert sum(bank.per_area_count().values()) == 59
    assert set(bank.per_area_count()) == set(AREAS)
    assert all(item.definition for item in bank.indicators)
    assert len({item.key for item in bank.indicators}) == 59


def test_bank_rows_are_ordered_by_area() -> None:
    bank = IndicatorBank.from_csv(PROJECT_ROOT / "data" / "indicator_bank.csv")
    order = {area: index for index, area in enumerate(AREAS)}
    positions = [order[item.area] for item in bank.indicators]
    assert positions == sorted(positions)


def test_empty_bank_is_rejected() -> None:
    try:
        IndicatorBank(())
    except ValueError as error:
        assert "empty" in str(error)
    else:  # pragma: no cover - the raise above is the contract
        raise AssertionError("empty bank must be rejected")
