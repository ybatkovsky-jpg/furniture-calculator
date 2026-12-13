"""MCP-сервер БАЗИС: контракт инструментов без запуска GUI."""

from __future__ import annotations

from scripts.bazis_mcp_server import TOOLS, list_modules, tools_call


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
