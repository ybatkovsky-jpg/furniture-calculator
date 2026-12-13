"""Импорт спецификации БАЗИС: документированная схема XML."""

from __future__ import annotations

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


def test_parse_documented_panel_edges_and_materials() -> None:
    spec = parse_bazis_spec(XML)
    assert spec.complete is True
    panel = spec.products[0]["panels"][0]
    assert panel["length_mm"] == 704
    assert panel["width_mm"] == 520
    assert panel["thickness_mm"] == 16
    assert panel["quantity"] == 2
    assert panel["edges"][0]["length_mm"] == 1408
    assert panel["edges"][0]["side"] == 1
    assert spec.products[0]["extra_materials"][0]["name"] == "Направляющая"


def test_missing_dimensions_are_warnings_not_zeros() -> None:
    spec = parse_bazis_spec(
        """<Проект Наименование="P"><Изделие><Наименование>X</Наименование>
        <СписокЭлементов><Объект><ТипОбъекта>Панель</ТипОбъекта>
        <Наименование>Без размеров</Наименование></Объект></СписокЭлементов>
        </Изделие></Проект>"""
    )
    assert spec.complete is False
    assert any("длины/ширины" in warning for warning in spec.warnings)


def test_wrong_root_is_rejected() -> None:
    try:
        parse_bazis_spec("<Модель/>")
    except ValueError as exc:
        assert "Проект" in str(exc)
    else:
        raise AssertionError("ожидалась ошибка корня")
