"""Этап 5: три редактируемые комплектации, Blender и клиентское КП."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "docs/bazis/working_library/orders/E2E-01"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_three_editable_configurations_from_one_order():
    result = _load(FOLDER / "E2E-01_CLIENT_KP_RESULT.json")
    assert result["order_id"] == "E2E-01"
    assert result["same_geometry"] is True
    assert result["status"] == "preliminary_blocked_prices"
    configurations = result["configurations"]
    assert [row["tier"] for row in configurations] == [
        "base", "standard", "comfort",
    ]
    cash = [row["final_cash"] for row in configurations]
    assert cash == [121153.52, 143576.17, 177827.06]
    assert len(set(cash)) == 3
    articles = set()
    for row in configurations:
        path = ROOT / "docs/bazis/working_library" / row["file"]
        assert path.is_file()
        config = _load(path)
        assert config["editable"] is True
        assert config["order_id"] == "E2E-01"
        assert config["tier"] == row["tier"]
        assert config["geometry_source"] == "orders\\E2E-01\\E2E-01_TREE.json"
        assert config["order_b3d"].endswith("E2E-01.b3d")
        assert config["client_price"]["available"] is False
        assert config["procurement"]["lines"]
        articles.add(
            (config.get("selections") or {}).get("facades", {}).get(
                "article"
            )
        )
    assert len(articles) == 3
    assert all(
        row["client_price_available"] is False
        for row in configurations
    )


def test_blender_scene_uses_real_tiers_and_panels():
    result = _load(FOLDER / "E2E-01_CLIENT_KP_RESULT.json")
    blender = result["blender"]
    assert blender["previews"]
    assert set(blender["previews"]) == {"base", "standard", "comfort"}
    assert (ROOT / "docs/bazis/working_library" / blender["blend_file"]).is_file()
    assert (
        ROOT / "docs/bazis/working_library" / blender["geometry_file"]
    ).is_file()
    geometry = _load(
        ROOT / "docs/bazis/working_library" / blender["geometry_file"]
    )
    assert geometry["layout"] == "visual_rows"
    assert len(geometry["modules"]) == 4
    assert sum(len(module["panels"]) for module in geometry["modules"]) == 43
    assert set(geometry["tiers"]) == {"base", "standard", "comfort"}
    for tier in ("base", "standard", "comfort"):
        article_map = geometry["tiers"][tier]["articles"]
        assert article_map["ldsp"]["article"]
        assert article_map["facades_18"]["article"]
        preview = (
            ROOT / "docs/bazis/working_library"
            / blender["previews"][tier]
        )
        assert preview.is_file()
        assert preview.stat().st_size > 10_000


def test_client_kp_has_variants_composition_prices_and_payment_terms():
    import fitz

    result = _load(FOLDER / "E2E-01_CLIENT_KP_RESULT.json")
    kp = result["client_kp"]
    pdf_path = ROOT / "docs/bazis/working_library" / kp["pdf"]
    docx_path = ROOT / "docs/bazis/working_library" / kp["docx"]
    assert pdf_path.is_file()
    assert docx_path.is_file()
    assert pdf_path.stat().st_size > 50_000
    assert docx_path.stat().st_size > 100_000
    doc = fitz.open(pdf_path)
    try:
        text = "\n".join(page.get_text() for page in doc)
        image_count = sum(len(page.get_images()) for page in doc)
        pages = [page.get_text() for page in doc]
        page_images = [len(page.get_images()) for page in doc]
    finally:
        doc.close()
    for expected in (
        "E2E-01", "Стандарт", "Премиум", "VIP",
        "Вариант 1", "Модуль", "Стоимость",
        "Срок изготовления", "Предоплата 50 %",
        "Условия", "Предварительное предложение",
        "Корпус:", "Фасады:",
    ):
        assert expected in text, expected
    assert image_count >= 11
    assert page_images[0] >= 2  # логотип и обложка-визуализация
    for number, price in ((1, "121 154"), (2, "143 576"), (3, "177 827")):
        index = next(
            index for index, page_text in enumerate(pages)
            if f"Вариант {number}." in page_text
        )
        assert price in pages[index]
        assert page_images[index] >= 2  # визуализация + логотип в шапке
    assert any("Техническое приложение" in page for page in pages)
    assert any("Условия" in page for page in pages)


def test_kp_images_and_prices_match_configuration_ids():
    report = json.loads(
        (
            FOLDER / "KP_IMAGE_MATCH_2026-12-16.json"
        ).read_text(encoding="utf-8")
    )
    assert report["all_images_match"] is True
    assert report["all_prices_match"] is True
    assert {row["tier"] for row in report["rows"]} == {
        "base", "standard", "comfort",
    }
    for row in report["rows"]:
        assert row["pdf_has_configuration_id"] is True
        assert row["pdf_has_snapshot_id"] is True
        assert row["docx_has_configuration_id"] is True
        assert row["docx_has_snapshot_id"] is True
        assert row["docx_header_has_image"] is True
    assert "121 154" in text
    assert "143 576" in text
    assert "177 827" in text
