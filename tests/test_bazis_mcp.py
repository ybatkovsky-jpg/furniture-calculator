"""MCP-сервер БАЗИС: контракт инструментов без запуска GUI."""

from __future__ import annotations

from scripts.bazis_mcp_server import (
    TOOLS,
    edge_geometry,
    extract_bom,
    extract_edges,
    extract_hardware,
    extract_panels,
    list_modules,
    tools_call,
)


def test_required_tools_are_declared() -> None:
    required = {
        "bazis_health",
        "bazis_get_capabilities",
        "bazis_list_modules",
        "bazis_inspect_module",
        "bazis_load_model",
        "bazis_create_project",
        "bazis_insert_module",
        "bazis_resize_module",
        "bazis_assemble",
        "bazis_get_panels",
        "bazis_get_edgebanding",
        "bazis_get_hardware",
        "bazis_export_bom",
        "bazis_save_model",
        "bazis_export_3d",
        "bazis_job_status",
        "bazis_cancel_job",
    }
    assert required.issubset(TOOLS)


def test_unavailable_operations_are_explicit() -> None:
    assert tools_call("bazis_create_project", {})["status"] == "NOT_IMPLEMENTED"
    assert tools_call("bazis_export_bom", {})["status"] == "NOT_IMPLEMENTED"
    assert tools_call("bazis_get_edgebanding", {})["status"] == "error"
    assert tools_call("bazis_get_hardware", {})["status"] == "error"
    assert tools_call("bazis_resize_module", {})["status"] == "UNSUPPORTED"


def test_module_listing_returns_real_metadata() -> None:
    result = list_modules("", limit=3)
    assert result["count"] <= 3
    for item in result["modules"]:
        assert item["path"].endswith(".b3d")
        assert item["bytes"] > 0


def _tree() -> dict:
    return {
        "objects": [
            {
                "name": "Бок",
                "w": 100,
                "h": 200,
                "thickness": 16,
                "material": "ЛДСП 16мм",
                "butts": [{"elem": 0, "material": "Кромка", "sign": "1"}],
                "contour": [{"len": 100}],
            },
            {"name": "Панель", "w": 50, "h": 50, "thickness": 20, "material": "Хром"},
            {"name": "Профиль1", "w": 0, "h": 0, "thickness": -30, "material": "Хром"},
            {"name": "Петля накладная PS0"},
            {"name": "Плечо петли"},
            {"name": "Короб ящика"},
            {"name": "ШН720 модуль"},
        ]
    }


def test_panels_exclude_chrome_and_profiles() -> None:
    result = extract_panels(_tree())
    assert result["panel_count"] == 1
    assert result["profile_count"] == 2


def test_edge_length_comes_from_contour() -> None:
    result = extract_edges(_tree())
    assert result["edge_count"] == 1
    assert result["total_m"] == 0.1


def test_edge_code_gives_thickness_and_width() -> None:
    assert edge_geometry("Кромка K04x19-S1") == (0.4, 19.0)
    assert edge_geometry("Кромка K04x43-S/ST") == (0.4, 43.0)


def test_hardware_separates_components_and_modules() -> None:
    result = extract_hardware(_tree())
    assert result["hardware"] == {"Петля накладная PS0": 1}
    assert result["hinge_components"] == {"Плечо петли": 1}
    assert result["drawer_components"] == {"Короб ящика": 1}


def test_bom_is_explicitly_partial() -> None:
    result = extract_bom(_tree())
    assert result["status"] == "PARTIAL"
    assert result["complete"] is False
    assert result["panel_count"] == 1
    assert result["edge_count"] == 1
