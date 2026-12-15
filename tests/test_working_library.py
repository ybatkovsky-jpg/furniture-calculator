"""Рабочая библиотека: коммерческий прайс, раскрой и допуски."""

from __future__ import annotations

import asyncio
import copy
import json

import pytest

from app.services.bazis_real_kitchen_materials import load_project_catalog
from app.services.bazis_working_library import (
    LIBRARY_DIR,
    library_price_matches,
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


def test_l1_u1_use_commercial_price_pipeline_and_real_order_nesting():
    library = _library()
    by_id = {item["real_module_id"]: item for item in library["constructions"]}
    assert {"L1", "U1"} <= set(by_id)
    for module_id in ("L1", "U1"):
        record = by_id[module_id]
        assert record["approvals"] == {}
        assert record["approval_status"] == "pending"
        assert record["status"] == "software_checked_with_blockers"
        checks = {
            item["name"]: item["ok"]
            for item in record["software_verification"]["checks"]
        }
        assert checks["dimensions"] is True
        assert checks["required_elements"] is True
        assert checks["b3d_reload_and_hash"] is True
        # Сверловка в библиотечном B3D не выгружена — это отдельный блокер,
        # а не подмена программной проверки фактической приёмкой.
        assert checks["drilling_exported"] is False
        assert record["blocking_remarks"]
        assert record["technology_acceptance"]["status"] == "pending"
        assert record["financial"]["final_cash"] > record["financial"]["purchase_known"]
        assert record["procurement"]["nesting"]
        for layout in record["procurement"]["nesting"]:
            assert layout["layouts"]
            assert all(sheet["parts"] for sheet in layout["layouts"])
            for sheet in layout["layouts"]:
                for part in sheet["parts"]:
                    assert part["x_mm"] >= 0 and part["y_mm"] >= 0
                    assert (
                        part["x_mm"] + part["width_mm"]
                        <= sheet["width_mm"] + 1
                    )
        b3d = LIBRARY_DIR / record["b3d_file"]
        assert b3d.is_file()
        assert len(record["b3d_sha256"]) == 64
        assert hashlib_sha(b3d) == record["b3d_sha256"]


def hashlib_sha(path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_bazis_articles_are_matched_to_commercial_price_not_demo_prices():
    matches = library_price_matches()
    by_source = {item["source_name"]: item for item in matches}
    assert by_source["ЛДСП Lamarty 16мм\rLDSP/16-Lamarty"]["price_item_id"] == 302
    assert by_source["Фасад 19мм\rF/19"]["price_item_id"] == 306
    assert by_source["Стекло 05мм\rGls/05"]["price_item_id"] == 108
    assert by_source["Петля накладная\rPS0"]["price_item_id"] == 109
    assert by_source["Евровинт 7х50\rEK-7x50"]["price_item_id"] == 523
    catalog = load_project_catalog()
    catalog_ids = {
        int(row["id"]) for rows in catalog.values() for row in rows
    }
    assert all(item["price_item_id"] in catalog_ids for item in matches)
    record = _record(_library(), "L1")
    lines = record["procurement"]["lines"]
    lamarty = next(line for line in lines if line["price_item_id"] == 302)
    assert float(lamarty["unit_price_rub"]) == 5100.0
    assert lamarty["unit"] == "лист"
    assert "2023MKG" not in str(lamarty.get("price_source") or "")
    # Неподтверждённые позиции не получают цену из демо-базы БАЗИС.
    assert record["missing"]
    assert all(
        item["reason"] == "no_exact_price_match"
        for item in record["missing"]
    )
    assert record["complete"] is False


def test_combined_l1_u1_order_has_joint_nesting_and_common_finance():
    library = _library()
    combined = json.loads(
        (LIBRARY_DIR / library["combined_order_nesting"]["file"]).read_text(
            encoding="utf-8"
        )
    )
    procurement = combined["procurement"]
    nesting = procurement["nesting"]
    assert nesting
    keys = {item["key"] for item in nesting}
    # L1 F/19 и U1 F/18 — один коммерческий лист EVOGLOSS 18 мм.
    evogloss_groups = [
        item for item in nesting if item["price_item_id"] == 306
    ]
    assert len(evogloss_groups) == 1
    assert evogloss_groups[0]["sheets"] >= 1
    assert any(item["price_item_id"] == 302 for item in nesting)
    assert len(keys) >= 4
    for item in nesting:
        assert item["layouts"]
        assert all(sheet["parts"] for sheet in item["layouts"])
    assert combined["financial"]["purchase_known"] > 0
    assert combined["financial"]["final_cash"] > combined["financial"]["purchase_known"]
    assert combined["missing"]


def test_order_has_three_configurations_with_different_hinge_tiers():
    library = _library()
    configurations = library["combined_order_nesting"]["configurations"]
    assert set(configurations) == {"base", "standard", "comfort"}
    assert configurations["standard"]["purchase_known"] > configurations["base"]["purchase_known"]
    assert configurations["comfort"]["purchase_known"] > configurations["standard"]["purchase_known"]
    base = json.loads(
        (LIBRARY_DIR / "ORDER_BASE_2026-12-15.json").read_text(encoding="utf-8")
    )
    comfort = json.loads(
        (LIBRARY_DIR / "ORDER_COMFORT_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    assert base["tier"] == "base" and comfort["tier"] == "comfort"
    assert base["procurement"]["nesting"]
    assert comfort["procurement"]["nesting"]


def test_price_match_audit_checks_prices_units_formats_grain_and_kerf():
    audit = json.loads(
        (LIBRARY_DIR / "PRICE_MATCH_AUDIT_2026-12-15.json").read_text(
            encoding="utf-8"
        )
    )
    checks = audit["checks"]
    assert checks["all_matches_active"] is True
    assert checks["all_prices_positive"] is True
    assert checks["all_units_present"] is True
    assert checks["panel_sheet_formats_present"] is True
    assert checks["panel_grain_direction_explicit"] is True
    assert checks["saw_kerf_mm"] == 4
    assert checks["percent_sheet_reserves_used"] is False
    assert checks["percent_edge_reserves_used"] is False
    assert audit["matches"]
    assert audit["missing_commercial_articles"]


def test_all_eight_modules_are_prepared_and_acceptance_is_separate():
    library = _library()
    by_id = {item["real_module_id"]: item for item in library["constructions"]}
    assert set(by_id) == {"L1", "L2", "L3", "L4", "U1", "U2", "U3", "T1"}
    for record in by_id.values():
        assert (LIBRARY_DIR / record["b3d_file"]).is_file()
        assert record["approval_status"] == "pending"
        assert record["approvals"] == {}
        assert record["blocking_remarks"]
        assert record["technology_acceptance"]["status"] == "pending"
        assert record["software_verification"]["status"] == "failed"
        assert record["financial"]["final_cash"] >= record["financial"]["purchase_known"]
        assert record["procurement"]["nesting"] or record["procurement"]["lines"]
    assert by_id["U2"]["software_verification"]["checks"][1]["detail"]["actual"]["doors"] == 1
    assert by_id["U2"]["software_verification"]["checks"][1]["detail"]["actual"]["glass_shelves"] == 3
    # L3: библиотечная глубина 550 против цели 560 — размер не скрыт.
    l3_dims = by_id["L3"]["software_verification"]["checks"][0]
    assert l3_dims["ok"] is False
    assert l3_dims["detail"]["actual"]["depth"] == 550
    # U3: три створки, но библиотечных петель только 4 — комплектность не скрыта.
    u3_checks = {
        item["name"]: item for item in by_id["U3"]["software_verification"]["checks"]
    }
    assert u3_checks["dimensions"]["ok"] is True
    assert u3_checks["required_elements"]["ok"] is False
    assert u3_checks["required_elements"]["detail"]["actual"]["doors"] == 3
    assert u3_checks["required_elements"]["detail"]["actual"]["hinge_sets"] == 4


def test_library_versions_approvals_and_journal_survive_reload_in_sqlalchemy(
    tmp_path,
):
    from app.services.bazis_working_library_db import (
        approve_library_version,
        library_session,
        load_library_db,
        seed_library_db,
        upsert_record,
    )

    url = f"sqlite+aiosqlite:///{(tmp_path / 'library.db').as_posix()}"
    asyncio.run(seed_library_db(url=url))
    data = asyncio.run(load_library_db(url=url))
    assert len(data["constructions"]) == 8
    record = next(
        item for item in data["constructions"] if item["real_module_id"] == "L1"
    )
    assert record["version"] == 1
    assert record["approval_status"] == "pending"
    assert record["journal"]
    with pytest.raises(ValueError, match="блокирующие"):
        asyncio.run(approve_library_version(
            record["id"], version=1, role="manager",
            identity={"id": "m", "role": "manager", "authorized": True},
            evidence="проверка", b3d_sha256=record["b3d_sha256"],
            spec_sha256=record["spec_sha256"], url=url,
        ))
    async def clear_blockers():
        async with library_session(url) as session:
            current = next(
                item for item in data["constructions"]
                if item["real_module_id"] == "L1"
            )
            current["blocking_remarks"] = []
            current["technology_acceptance"]["blocking_remarks"] = []
            await upsert_record(session, current)
            await session.commit()

    asyncio.run(clear_blockers())
    with pytest.raises(ValueError):
        asyncio.run(approve_library_version(
            record["id"], version=1, role="manager",
            identity={"id": "m", "role": "manager", "authorized": True},
            evidence="проверка", b3d_sha256="0" * 64,
            spec_sha256=record["spec_sha256"], url=url,
        ))
    result = asyncio.run(approve_library_version(
        record["id"], version=1, role="manager",
        identity={"id": "m", "role": "manager", "authorized": True,
                  "at": "2026-12-15T00:00:00+00:00"},
        evidence="проверка", b3d_sha256=record["b3d_sha256"],
        spec_sha256=record["spec_sha256"], url=url,
    ))
    assert result["approval_status"] == "pending"
    assert result["approvals"]["manager"]["version_hash"] == record["version_hash"]
    result = asyncio.run(approve_library_version(
        record["id"], version=1, role="technologist",
        identity={"id": "t", "role": "technologist", "authorized": True,
                  "at": "2026-12-15T00:01:00+00:00"},
        evidence="проверка", b3d_sha256=record["b3d_sha256"],
        spec_sha256=record["spec_sha256"], url=url,
    ))
    assert result["approval_status"] == "approved"
    reloaded = asyncio.run(load_library_db(url=url))
    saved = next(
        item for item in reloaded["constructions"]
        if item["real_module_id"] == "L1"
    )
    assert saved["approval_status"] == "approved"
    assert saved["approvals"]["manager"]["user_id"] == "m"
    assert saved["approvals"]["technologist"]["spec_sha256"] == record["spec_sha256"]


def test_approval_requires_both_roles_and_is_blocked_by_remarks():
    library = copy.deepcopy(_library())
    record = _record(library, "L1")
    base = {
        "id": record["id"],
        "version": record["version"],
        "b3d_sha256": record["b3d_sha256"],
        "spec_sha256": record["spec_sha256"],
        "evidence": "проверен технологом по B3D и спецификации",
    }
    authorized_manager = {
        "id": "manager-1", "role": "manager", "authorized": True,
    }
    authorized_technologist = {
        "id": "tech-1", "role": "technologist", "authorized": True,
    }
    # Блокирующие замечания не дают утвердить версию.
    with pytest.raises(ValueError, match="блокирующие"):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity=authorized_manager, evidence=base["evidence"],
            b3d_sha256=base["b3d_sha256"], spec_sha256=base["spec_sha256"],
        )
    # Для проверки механизма подписи снимаем только блокеры в копии.
    record["blocking_remarks"] = []
    record["technology_acceptance"]["blocking_remarks"] = []
    with pytest.raises(ValueError):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity=authorized_manager, evidence=base["evidence"],
            b3d_sha256="0" * 64, spec_sha256=base["spec_sha256"],
        )
    with pytest.raises(ValueError):
        record_approval(
            library, base["id"], version=1, role="manager",
            identity=authorized_manager, evidence=base["evidence"],
            b3d_sha256=base["b3d_sha256"], spec_sha256="0" * 64,
        )
    with pytest.raises(PermissionError):
        record_approval(
            library, base["id"], version=1, role="technologist",
            identity=authorized_manager, evidence=base["evidence"],
            b3d_sha256=base["b3d_sha256"], spec_sha256=base["spec_sha256"],
        )
    manager = record_approval(
        library, base["id"], version=1, role="manager",
        identity=authorized_manager, evidence=base["evidence"],
        b3d_sha256=base["b3d_sha256"], spec_sha256=base["spec_sha256"],
    )
    assert manager["approval_status"] == "pending"
    approved = record_approval(
        library, base["id"], version=1, role="technologist",
        identity=authorized_technologist, evidence=base["evidence"],
        b3d_sha256=base["b3d_sha256"], spec_sha256=base["spec_sha256"],
    )
    assert approved["approval_status"] == "approved"
    assert approved["approvals"]["technologist"]["version"] == 1
    assert approved["approvals"]["technologist"]["spec_sha256"] == base["spec_sha256"]
    # Публикационный файл тест не меняет.
    assert _record(_library(), "L1")["approvals"] == {}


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
