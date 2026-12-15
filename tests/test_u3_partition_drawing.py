"""Чертёж U3 для фактической приёмки технологом."""

from __future__ import annotations

import json

from app.services.bazis_working_library import LIBRARY_DIR


def _data() -> dict:
    return json.loads(
        (LIBRARY_DIR / "U3_PARTITION_ACCEPTANCE_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )


def test_u3_drawing_has_three_doors_six_hinges_and_six_plates():
    data = _data()
    assert data["module"] == "U3"
    assert data["production_verified"] is False
    assert data["status"] == "pending_technologist_acceptance"
    assert data["counts"] == {
        "doors": 3,
        "hinges": 6,
        "plates": 6,
        "partition_plates": 2,
        "partition_holes": 4,
    }
    assert all(row["all_components_present"] for row in data["hinges"])
    assert len({row["id"] for row in data["hinges"]}) == 6
    assert len({row["id"] for row in data["plates"]}) == 6
    # На перегородке две планки; остальные — на боковинах.
    assert sum(
        1 for row in data["plates"] if row["side"] == "перегородка"
    ) == 2


def test_u3_drawing_files_exist_and_signature_fields_are_empty():
    for name in (
        "U3_PARTITION_ACCEPTANCE_2026-12-15.svg",
        "U3_PARTITION_ACCEPTANCE_2026-12-15.pdf",
    ):
        path = LIBRARY_DIR / name
        assert path.is_file()
        assert path.stat().st_size > 5_000
    svg = (
        LIBRARY_DIR / "U3_PARTITION_ACCEPTANCE_2026-12-15.svg"
    ).read_text(encoding="utf-8", errors="replace")
    assert "U3" in svg
    data = _data()
    assert data["signature_fields"]["technologist"] is None
    assert data["signature_fields"]["manager"] is None
    assert "подпись" in data["signature_fields"]["note"].lower()
