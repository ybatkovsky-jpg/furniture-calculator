"""Loss-aware import of native BAZIS XML (documented 2022 fields).

Parsing is not technological approval. Preserve unsupported elements and all
objects so that a technologist can reconcile the export with the CAD model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

SCHEMA_VERSION = "bazis-spec-2022"
MAX_XML_BYTES = 20 * 1024 * 1024


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("DOCTYPE is not supported in BAZIS specifications")


def _text(node: ET.Element, tag: str) -> str | None:
    child = node.find(tag)
    if child is None or child.text is None:
        return None
    return child.text.strip() or None


def _float(node: ET.Element, tag: str) -> float | None:
    value = _text(node, tag)
    if value is None:
        return None
    try:
        number = float(value.replace(",", "."))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _xml(node: ET.Element) -> str:
    return ET.tostring(node, encoding="unicode")


@dataclass
class BazisSpec:
    project: dict
    products: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def parse_complete(self) -> bool:
        """All required documented fields passed the import checks."""
        return bool(self.products) and not self.warnings

    @property
    def complete(self) -> bool:
        """Neither a CAD tree nor an unreviewed XML export certifies a BOM."""
        return False

    def as_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "project": self.project,
            "products": self.products,
            "warnings": self.warnings,
            "parse_complete": self.parse_complete,
            "complete": self.complete,
            "production_verified": False,
        }


class _Import:
    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.unknown: list[dict] = []

    def warn(self, path: str, message: str) -> None:
        self.warnings.append(f"{path}: {message}")

    def inspect(self, node: ET.Element, path: str, *, fields=(), groups=(), attributes=()) -> None:
        """Unknown and duplicate scalar fields must not disappear silently."""
        seen = set()
        for index, child in enumerate(node):
            child_path = f"{path}/{child.tag}[{index}]"
            if child.tag not in fields and child.tag not in groups:
                self.unknown.append({"path": child_path, "xml": _xml(child)})
                self.warn(child_path, "неподдерживаемый элемент XML")
            elif child.tag in fields:
                if child.tag in seen:
                    self.warn(child_path, "повтор одиночного поля XML")
                seen.add(child.tag)
                if len(child) or child.attrib:
                    self.unknown.append({"path": child_path, "xml": _xml(child)})
                    self.warn(child_path, "неподдерживаемая структура поля")
        if set(node.attrib) - set(attributes):
            self.warn(path, "неподдерживаемые атрибуты XML")

    def positive(self, record: dict, key: str, path: str) -> None:
        value = record.get(key)
        if value is None or value <= 0:
            self.warn(path, f"нет корректного положительного значения {key}")

    def edges(self, obj: ET.Element, path: str) -> list[dict]:
        result = []
        for side in range(1, 5):
            for i, container in enumerate(obj.findall(f"СписокКромок{side}")):
                base = f"{path}/СписокКромок{side}[{i}]"
                self.inspect(container, base, groups=("Кромка",))
                for j, edge in enumerate(container.findall("Кромка")):
                    p = f"{base}/Кромка[{j}]"
                    self.inspect(edge, p, fields=("Наименование", "Код", "Длина", "Ширина", "Толщина"))
                    row = {"side": side, "name": _text(edge, "Наименование"),
                           "code": _text(edge, "Код"), "length_mm": _float(edge, "Длина"),
                           "width_mm": _float(edge, "Ширина"), "thickness_mm": _float(edge, "Толщина"),
                           "source_path": p}
                    for key in ("length_mm", "width_mm", "thickness_mm"):
                        self.positive(row, key, p)
                    if not (row["name"] or row["code"]):
                        self.warn(p, "не идентифицирована кромка")
                    result.append(row)
        return result

    def rows(self, parent: ET.Element, path: str, *, operations: bool = False) -> list[dict]:
        group, tag = (("СписокОпераций", "СдельнаяОперация") if operations
                      else ("ДополнительныеМатериалы", "Материал"))
        fields = ("Наименование", "Код", "Количество", "ЕдИзм", "Цена")
        if operations:
            fields += ("Трудоемкость",)
        result = []
        for i, container in enumerate(parent.findall(group)):
            base = f"{path}/{group}[{i}]"
            self.inspect(container, base, groups=(tag,))
            for j, item in enumerate(container.findall(tag)):
                p = f"{base}/{tag}[{j}]"
                self.inspect(item, p, fields=fields)
                row = {"name": _text(item, "Наименование"), "code": _text(item, "Код"),
                       "quantity": _float(item, "Количество"), "unit": _text(item, "ЕдИзм"),
                       "price": _float(item, "Цена"), "source_path": p}
                if operations:
                    row["labor"] = _float(item, "Трудоемкость")
                else:
                    row["purchase_verified"] = False
                self.positive(row, "quantity", p)
                if not row["unit"] or not (row["name"] or row["code"]):
                    self.warn(p, "нет единицы или идентификатора позиции")
                result.append(row)
        return result

    def object(self, obj: ET.Element, path: str) -> dict:
        self.inspect(obj, path,
                     fields=("ТипОбъекта", "Наименование", "Код", "КодДетали", "Длина", "Ширина",
                             "ОбщаяТолщина", "Количество", "ОриентацияТекстуры"),
                     groups=tuple(f"СписокКромок{i}" for i in range(1, 5))
                     + ("ДополнительныеМатериалы", "СписокОпераций"))
        row = {"type": _text(obj, "ТипОбъекта"), "name": _text(obj, "Наименование"),
               "code": _text(obj, "Код"), "part_code": _text(obj, "КодДетали"),
               "length_mm": _float(obj, "Длина"), "width_mm": _float(obj, "Ширина"),
               "thickness_mm": _float(obj, "ОбщаяТолщина"), "quantity": _float(obj, "Количество"),
               "texture_orientation": _text(obj, "ОриентацияТекстуры"),
               "edges": self.edges(obj, path), "extra_materials": self.rows(obj, path),
               "operations": self.rows(obj, path, operations=True), "source_path": path,
               "purchase_verified": False}
        self.positive(row, "quantity", path)
        if row["type"] == "Панель":
            if any(row[k] is None or row[k] <= 0 for k in ("length_mm", "width_mm")):
                self.warn(path, "нет длины/ширины или размер неположительный")
            self.positive(row, "thickness_mm", path)
        else:
            self.warn(path, "непанельный объект сохранён, но закупочная классификация не подтверждена")
        return row


def parse_bazis_spec(xml_text: str | bytes) -> BazisSpec:
    size = len(xml_text.encode("utf-8")) if isinstance(xml_text, str) else len(xml_text)
    if size > MAX_XML_BYTES:
        raise ValueError("BAZIS XML exceeds import size limit")
    root = ET.fromstring(xml_text, parser=ET.XMLParser(target=_NoDoctype()))
    if root.tag != "Проект":
        raise ValueError(f"ожидался корень Проект, получено {root.tag}")
    imp = _Import()
    imp.inspect(root, "Проект", groups=("Изделие",), attributes=("Наименование", "Номер", "Версия"))
    project = {"name": root.get("Наименование"), "number": root.get("Номер"),
               "version": root.get("Версия"), "source_format": "native_xml",
               "source_xml": _xml(root)}
    products = []
    for i, product in enumerate(root.findall("Изделие")):
        path = f"Проект/Изделие[{i}]"
        imp.inspect(product, path, fields=("Наименование", "Артикул", "Позиция", "Количество"),
                    groups=("СписокЭлементов", "ДополнительныеМатериалы", "СписокОпераций"))
        panels, others = [], []
        for j, group in enumerate(product.findall("СписокЭлементов")):
            base = f"{path}/СписокЭлементов[{j}]"
            imp.inspect(group, base, groups=("Объект",))
            for k, obj in enumerate(group.findall("Объект")):
                row = imp.object(obj, f"{base}/Объект[{k}]")
                (panels if row["type"] == "Панель" else others).append(row)
        record = {"name": _text(product, "Наименование"), "article": _text(product, "Артикул"),
                  "position": _text(product, "Позиция"), "quantity": _float(product, "Количество"),
                  "panels": panels, "other_objects": others,
                  "extra_materials": imp.rows(product, path),
                  "operations": imp.rows(product, path, operations=True), "source_path": path}
        imp.positive(record, "quantity", path)
        if not panels and not others and not record["extra_materials"]:
            imp.warn(path, "нет объектов или материалов изделия")
        products.append(record)
    if not products:
        imp.warnings.append("нет ни одного изделия")
    project["unknown_elements"] = imp.unknown
    return BazisSpec(project=project, products=products, warnings=imp.warnings)
