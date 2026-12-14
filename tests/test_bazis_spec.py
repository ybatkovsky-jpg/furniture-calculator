"""Native XML parsing; fixture is synthetic, not a production export."""
from __future__ import annotations

from xml.etree import ElementTree as ET

import pytest

from app.services import bazis_spec
from app.services.bazis_spec import parse_bazis_spec

XML = """<?xml version="1.0" encoding="utf-8"?>
<Проект Наименование="Тест" Номер="1" Версия="2022.12.21">
  <Изделие>
    <Наименование>Тумба</Наименование>
    <Артикул>M-01</Артикул>
    <Количество>1</Количество>
    <СписокЭлементов>
      <Объект>
        <ТипОбъекта>Панель</ТипОбъекта>
        <Наименование>Боковина</Наименование>
        <Код>P-01</Код>
        <Длина>704</Длина>
        <Ширина>520</Ширина>
        <ОбщаяТолщина>16</ОбщаяТолщина>
        <Количество>2</Количество>
        <ОриентацияТекстуры>Вдоль</ОриентацияТекстуры>
        <СписокКромок1>
          <Кромка>
            <Наименование>ABS 0.8</Наименование>
            <Код>E-08</Код>
            <Длина>1408</Длина>
            <Ширина>19</Ширина>
            <Толщина>0.8</Толщина>
          </Кромка>
        </СписокКромок1>
      </Объект>
    </СписокЭлементов>
    <ДополнительныеМатериалы>
      <Материал>
        <Наименование>Направляющая</Наименование>
        <Код>H-01</Код>
        <Количество>2</Количество>
        <ЕдИзм>шт</ЕдИзм>
      </Материал>
    </ДополнительныеМатериалы>
  </Изделие>
</Проект>
"""


def test_parse_documented_panel_edges_and_materials():
    spec = parse_bazis_spec(XML)
    assert spec.parse_complete
    assert not spec.complete
    assert not spec.as_dict()["production_verified"]
    panel = spec.products[0]["panels"][0]
    assert panel["length_mm"] == 704
    assert panel["width_mm"] == 520
    assert panel["thickness_mm"] == 16
    assert panel["quantity"] == 2
    assert panel["edges"][0]["length_mm"] == 1408
    assert panel["edges"][0]["side"] == 1
    assert spec.products[0]["extra_materials"][0]["name"] == "Направляющая"
    assert not spec.products[0]["extra_materials"][0]["purchase_verified"]


def test_missing_dimensions_are_warnings_not_zeros():
    spec = parse_bazis_spec(XML.replace("<Длина>704</Длина>", ""))
    assert not spec.parse_complete
    assert spec.products[0]["panels"][0]["length_mm"] is None
    assert any("длины/ширины" in warning for warning in spec.warnings)


def test_wrong_root_is_rejected():
    with pytest.raises(ValueError, match="Проект"):
        parse_bazis_spec("<Модель/>")


def test_nonpanel_objects_are_retained_without_claiming_procurement():
    xml = XML.replace("</СписокЭлементов>", """<Объект><ТипОбъекта>Фурнитура</ТипОбъекта>
        <Наименование>Петля</Наименование><Количество>4</Количество></Объект></СписокЭлементов>""")
    spec = parse_bazis_spec(xml)
    row = spec.products[0]["other_objects"][0]
    assert row["name"] == "Петля" and row["quantity"] == 4
    assert not row["purchase_verified"]
    assert not spec.parse_complete


def test_unknown_machining_is_retained_and_flagged():
    xml = XML.replace("</Объект>", "<Отверстия><Отверстие X='37' Y='60'/></Отверстия></Объект>")
    spec = parse_bazis_spec(xml)
    unknown = spec.project["unknown_elements"]
    assert len(unknown) == 1
    assert "Отверстия" in unknown[0]["path"]
    assert ET.fromstring(unknown[0]["xml"])[0].attrib == {"X": "37", "Y": "60"}
    assert "Отверстия" in spec.project["source_xml"]
    assert not spec.parse_complete


@pytest.mark.parametrize("value", ["NaN", "inf", "-1", "0", "bad"])
def test_bad_dimensions_do_not_pass_import(value):
    spec = parse_bazis_spec(XML.replace("<Длина>704</Длина>", f"<Длина>{value}</Длина>"))
    assert not spec.parse_complete
    assert not spec.complete


def test_repeat_scalar_is_flagged():
    spec = parse_bazis_spec(XML.replace("<Длина>704</Длина>", "<Длина>704</Длина><Длина>800</Длина>"))
    assert not spec.parse_complete
    assert any("повтор одиночного" in warning for warning in spec.warnings)


def test_repeated_containers_are_not_lost():
    xml = XML.replace("</СписокЭлементов>", "</СписокЭлементов><СписокЭлементов>"
                      "<Объект><ТипОбъекта>Фурнитура</ТипОбъекта><Количество>1</Количество>"
                      "</Объект></СписокЭлементов>")
    spec = parse_bazis_spec(xml)
    assert len(spec.products[0]["panels"]) == 1
    assert len(spec.products[0]["other_objects"]) == 1


def test_empty_product_not_complete():
    spec = parse_bazis_spec("<Проект><Изделие><Количество>1</Количество></Изделие></Проект>")
    assert not spec.parse_complete


def test_quantity_and_edge_dimensions_are_validated():
    spec = parse_bazis_spec(XML.replace("<Количество>2</Количество>", "<Количество>0</Количество>")
                           .replace("<Толщина>0.8</Толщина>", "<Толщина>-1</Толщина>"))
    assert not spec.parse_complete
    assert any("quantity" in warning for warning in spec.warnings)
    assert any("thickness_mm" in warning for warning in spec.warnings)


def test_dtd_is_rejected():
    with pytest.raises(ValueError, match="DOCTYPE"):
        parse_bazis_spec('<!DOCTYPE Проект [<!ENTITY x "test">]><Проект>&x;</Проект>')


def test_input_size_is_limited(monkeypatch):
    monkeypatch.setattr(bazis_spec, "MAX_XML_BYTES", 10)
    with pytest.raises(ValueError, match="size limit"):
        parse_bazis_spec(XML)
