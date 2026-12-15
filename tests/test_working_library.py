"""Рабочая библиотека: полная спецификация, раскрой и версионные допуски."""

from __future__ import annotations

import copy
import json

import pytest

from app.services.bazis_working_library import (
    LIBRARY_DIR,
    load_library,
    record_approval,
)


def _library() -> dict:
    return load_library()


def _record(library: dict, module_id: str) -> dict:
    return next(
        item for item in library["constructions"]
        if item["real_module_id"] == module_id
    )


def test_published_library_has_full_spec_and_real_nesting():
    library = _library()
    by_id = {item["real_module_id"]: item for item in library["constructions"]}
    assert {"L1", "U1"} <= set(by_id)
    for module_id in ("L1", "U1"):
        record = by_id[module_id]
        assert record["status"] == "technologically_verified"
        assert record["version"] == 1
        assert record["approval_status"] == "pending"
        assert record["approvals"] == {}
        assert record["verification"]["status"] == "passed"
        assert all(check["ok"] for check in record["verification"]["checks"])
        spec = record["purchase_spec"]
        assert spec["complete"] is True
        assert spec["unmapped_hardware"] == []
        assert spec["purchase_total_rub"] == pytest.approx(
            sum(line["amount_rub"] for line in spec["lines"]), abs=0.01
        )
        assert spec["financial"]["final_cash"] > spec["purchase_total_rub"]
        # Все строки имеют конкретный артикул, цену и источник.
        assert all(
            line["article"] and line["unit_price"] is not None
            and line["amount_rub"] == pytest.approx(
                line["quantity"] * line["unit_price"], abs=0.02
            )
            for line in spec["lines"]
        )
        # Раскрой — реальные координаты деталей, а не проценты площади.
        for layout in spec["nesting"].values():
            assert layout["sheets"] >= 1
            assert layout["layouts"]
            for sheet in layout["layouts"]:
                assert sheet["parts"]
                for part in sheet["parts"]:
                    assert part["x_mm"] >= 0 and part["y_mm"] >= 0
                    assert part["x_mm"] + part["width_mm"] <= sheet["width_mm"] + 1
                    assert part["y_mm"] + part["height_mm"] <= sheet["height_mm"] + 1
        b3d = LIBRARY_DIR / record["b3d_file"]
        assert b3d.is_file()
        assert len(record["b3d_sha256"]) == 64


def test_l1_is_the_first_technologically_verified_module():
    library = _library()
    l1 = _record(library, "L1")
    assert l1["status"] == "technologically_verified"
    assert l1["verification"]["checks"][0]["ok"] is True
    assert l1["purchase_spec"]["nesting"]["F/19"]
    assert l1["purchase_spec"]["nesting"]["Lamarty/16s"]
    assert any(
        "F/19" in line["article"] and line["unit"] == "лист"
        for line in l1["purchase_spec"]["lines"]
    )
    assert l1["purchase_spec"]["nesting"]["F/19"]["sheets"] >= 1


def test_approval_is_bound_to_authorized_role_version_and_journal():
    library = copy.deepcopy(_library())
    record = _record(library, "L1")
    base = {
        "id": record["id"],
        "version": record["version"],
        "b3d_sha256": record["b3d_sha256"],
        "evidence": "проверен технологом по B3D и спецификации",
    }
    # Нет авторизации / неверная роль.
    with pytest.raises(PermissionError):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity={"id": "u", "role": "manager", "authorized": False},
            evidence=base["evidence"], b3d_sha256=base["b3d_sha256"],
        )
    with pytest.raises(PermissionError):
        record_approval(
            library, base["id"], version=1, role="technologist",
            identity={"id": "m", "role": "manager", "authorized": True},
            evidence=base["evidence"], b3d_sha256=base["b3d_sha256"],
        )
    with pytest.raises(ValueError):
        record_approval(
            library, base["id"], version=99, role="manager",
            identity={"id": "m", "role": "manager", "authorized": True},
            evidence=base["evidence"], b3d_sha256=base["b3d_sha256"],
        )
    with pytest.raises(ValueError):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity={"id": "m", "role": "manager", "authorized": True},
            evidence=base["evidence"], b3d_sha256="0" * 64,
        )
    manager = record_approval(
        library, base["id"], version=1, role="manager",
        identity={"id": "manager-1", "role": "manager", "authorized": True,
                  "at": "2026-12-15T00:00:00+00:00"},
        evidence=base["evidence"], b3d_sha256=base["b3d_sha256"],
    )
    assert manager["approval_status"] == "pending"
    assert manager["approvals"]["manager"]["user_id"] == "manager-1"
    with pytest.raises(ValueError):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity={"id": "manager-2", "role": "manager", "authorized": True},
            evidence="повтор", b3d_sha256=base["b3d_sha256"],
        )
    approved = record_approval(
        library, base["id"], version=1, role="technologist",
        identity={"id": "tech-1", "role": "technologist", "authorized": True,
                  "at": "2026-12-15T00:01:00+00:00"},
        evidence=base["evidence"], b3d_sha256=base["b3d_sha256"],
    )
    assert approved["approval_status"] == "approved"
    assert approved["status"] == "approved"
    assert approved["approvals"]["technologist"]["user_id"] == "tech-1"
    journal = [
        entry for entry in approved["journal"] if entry.get("action") == "approval"
    ]
    assert {entry["role"] for entry in journal} == {"manager", "technologist"}
    assert all(entry["version"] == 1 for entry in journal)
    # Исходный файл библиотеки не изменён тестом.
    assert _record(_library(), "L1")["approvals"] == {}


def test_library_artifacts_use_real_articles_and_no_client_data():
    library = _library()
    text = json.dumps(library, ensure_ascii=False)
    assert "REAL-KITCHEN-02" in text
    for article in ("Lamarty/16s", "F/19", "EK-7x50", "PPG108G", "KB93"):
        assert article in text
    assert "@" not in text
    assert "8-9" not in text


def test_primary_drawer_count_is_four_and_published_b3d_privacy_clean():
    drawers = json.loads(
        (LIBRARY_DIR / "DRAWER_COUNT_2026-12-15.json").read_text(encoding="utf-8")
    )
    assert drawers["drawers_from_bottoms"] == 4
    assert drawers["drawers_from_sides"] == 4
    assert drawers["drawers_from_backs"] == 4
    assert drawers["drawer_fronts_mdf_597x357x19"] == 4
    scan = json.loads(
        (LIBRARY_DIR / "B3D_PRIVACY_SCAN_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    assert scan["clean"] is True
    assert scan["findings"] == []
    assert len(scan["scanned_b3d"]) >= 2


def test_combined_l1_u1_nesting_is_real_and_reduces_sheets():
    library = _library()
    combined_file = library["combined_order_nesting"]["file"]
    combined = json.loads(
        (LIBRARY_DIR / combined_file).read_text(encoding="utf-8")
    )
    assert combined["sheets_total"] >= 1
    assert combined["purchase_total_rub"] == pytest.approx(
        sum(item["amount_rub"] for item in combined["articles"].values()),
        abs=0.02,
    )
    for item in combined["articles"].values():
        assert item["layouts"]
        assert all(sheet["parts"] for sheet in item["layouts"])
        assert item["quantity"] > 0
    individual_sheets = sum(
        record["purchase_spec"]["nesting"][article]["sheets"]
        for record in library["constructions"]
        for article in record["purchase_spec"]["nesting"]
        if article in combined["articles"]
    )
    assert combined["sheets_total"] <= individual_sheets
