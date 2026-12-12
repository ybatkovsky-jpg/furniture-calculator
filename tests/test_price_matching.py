"""Сопоставление строк прайса: A/B/C/D."""

from __future__ import annotations

from scripts.price_matching import build, match_line


def _items():
    return [
        {
            "id": 1,
            "name": "Петля EVO 90",
            "category": "Петли",
            "brand": "EVO",
            "price_unit": "шт",
            "unit_price": 200,
            "thickness_mm": None,
        },
        {
            "id": 2,
            "name": "Петля Boyard 90 градусов",
            "category": "Петли",
            "brand": "BOYARD",
            "price_unit": "шт",
            "unit_price": 165,
            "thickness_mm": None,
        },
        {
            "id": 3,
            "name": "Направляющая скрытая",
            "category": "Направляющие",
            "brand": None,
            "price_unit": "шт",
            "unit_price": 500,
            "thickness_mm": None,
        },
    ]


def test_exact_name_and_unit_is_a() -> None:
    grade, item = match_line(
        {"metric": "hinges", "name": "Петля EVO 90", "quantity": 1, "amount": 200},
        _items(),
    )
    assert grade == "A"
    assert item["id"] == 1


def test_brand_and_tokens_is_b() -> None:
    grade, item = match_line(
        {
            "metric": "hinges",
            "name": "Петля Boyard 90",
            "quantity": 1,
            "amount": 165,
        },
        _items(),
    )
    assert grade == "B"
    assert item["id"] == 2


def test_partial_name_is_c() -> None:
    grade, item = match_line(
        {
            "metric": "guides",
            "name": "Направляющая скрытая 500",
            "quantity": 1,
            "amount": 500,
        },
        _items(),
    )
    assert grade == "C"
    assert item["id"] == 3


def test_unknown_is_d() -> None:
    grade, item = match_line(
        {
            "metric": "countertop",
            "name": "Столешница из камня",
            "quantity": 1,
            "amount": 50000,
        },
        _items(),
    )
    assert grade == "D"
    assert item is None


def test_saved_match_is_reused(monkeypatch) -> None:
    import app.services.price_match_store as store

    monkeypatch.setattr(
        store,
        "list_matches",
        lambda: [
            {
                "source_name": "Петля EVO 90",
                "price_item_id": 1,
            }
        ],
    )
    sheets = [
        {
            "items": [
                {
                    "metric": "hinges",
                    "name": "Петля EVO 90",
                    "quantity": 1,
                    "amount": 200,
                }
            ]
        }
    ]
    report = build(sheets, _items())
    assert report["confirmed"] == 1
    assert report["grades"]["A"] == 1
