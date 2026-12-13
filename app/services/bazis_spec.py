"""Импорт штатной спецификации БАЗИС (XML_structure.pdf, 2022).

Парсер не додумывает отсутствующие поля: они попадают в `unknown`/`warnings`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

SCHEMA_VERSION = "bazis-spec-2022"


def _text(node: ET.Element, tag: str) -> str | None:
    child = node.find(tag)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def _float(node: ET.Element, tag: str) -> float | None:
    value = _text(node, tag)
    if value is None:
        return None
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return None


@dataclass
class BazisSpec:
    project: dict
    products: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return bool(self.products) and not self.warnings

    def as_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "project": self.project,
            "products": self.products,
            "warnings": self.warnings,
            "complete": self.complete,
        }


def _parse_edges(obj: ET.Element) -> list[dict]:
    edges: list[dict] = []
    for index in range(1, 5):
        container = obj.find(f"СписокКромок{index}")
        if container is None:
            continue
        for edge in container.findall("Кромка"):
            edges.append(
                {
                    "side": index,
                    "name": _text(edge, "Наименование"),
                    "code": _text(edge, "Код"),
                    "length_mm": _float(edge, "Длина"),
                    "width_mm": _float(edge, "Ширина"),
                    "thickness_mm": _float(edge, "Толщина"),
                }
            )
    return edges


def _parse_materials(node: ET.Element | None) -> list[dict]:
    if node is None:
        return []
    return [
        {
            "name": _text(item, "Наименование"),
            "code": _text(item, "Код"),
            "quantity": _float(item, "Количество"),
            "unit": _text(item, "ЕдИзм"),
            "price": _float(item, "Цена"),
        }
        for item in node.findall("Материал")
    ]


def _parse_operations(node: ET.Element | None) -> list[dict]:
    if node is None:
        return []
    return [
        {
            "name": _text(item, "Наименование"),
            "code": _text(item, "Код"),
            "quantity": _float(item, "Количество"),
            "unit": _text(item, "ЕдИзм"),
            "price": _float(item, "Цена"),
            "labor": _float(item, "Трудоемкость"),
        }
        for item in node.findall("СдельнаяОперация")
    ]


def _parse_object(obj: ET.Element) -> dict:
    return {
        "type": _text(obj, "ТипОбъекта"),
        "name": _text(obj, "Наименование"),
        "code": _text(obj, "Код"),
        "part_code": _text(obj, "КодДетали"),
        "length_mm": _float(obj, "Длина"),
        "width_mm": _float(obj, "Ширина"),
        "thickness_mm": _float(obj, "ОбщаяТолщина"),
        "quantity": _float(obj, "Количество"),
        "texture_orientation": _text(obj, "ОриентацияТекстуры"),
        "edges": _parse_edges(obj),
        "extra_materials": _parse_materials(obj.find("ДополнительныеМатериалы")),
        "operations": _parse_operations(obj.find("СписокОпераций")),
    }


def parse_bazis_spec(xml_text: str | bytes) -> BazisSpec:
    root = ET.fromstring(xml_text)
    if root.tag != "Проект":
        raise ValueError(f"ожидался корень Проект, получено {root.tag}")
    project = {
        "name": root.get("Наименование"),
        "number": root.get("Номер"),
        "version": root.get("Версия"),
    }
    warnings: list[str] = []
    products: list[dict] = []
    for product in root.findall("Изделие"):
        panels = []
        for obj in product.findall("СписокЭлементов/Объект"):
            parsed = _parse_object(obj)
            if not parsed["length_mm"] or not parsed["width_mm"]:
                warnings.append(
                    f"{parsed.get('name') or 'объект'}: нет длины/ширины"
                )
            if parsed.get("type") == "Панель":
                panels.append(parsed)
        products.append(
            {
                "name": _text(product, "Наименование"),
                "article": _text(product, "Артикул"),
                "position": _text(product, "Позиция"),
                "quantity": _float(product, "Количество"),
                "panels": panels,
                "extra_materials": _parse_materials(
                    product.find("ДополнительныеМатериалы")
                ),
                "operations": _parse_operations(product.find("СписокОпераций")),
            }
        )
    if not products:
        warnings.append("нет ни одного изделия")
    return BazisSpec(project=project, products=products, warnings=warnings)
