"""Фирменный PDF коммерческого предложения (этап 9).

PDF собирается из того же снимка/вариантов, что DOCX: только клиентские
цены, без себестоимости, маржи и закупочных цен.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.services.kp_variants import Variant

logger = logging.getLogger(__name__)

FONT_CANDIDATES = (
    ("KPRegular", Path("C:/Windows/Fonts/arial.ttf")),
    ("KPRegular", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")),
)
BOLD_CANDIDATES = (
    ("KPBold", Path("C:/Windows/Fonts/arialbd.ttf")),
    ("KPBold", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
)


def _register_fonts() -> tuple[str, str]:
    regular = "Helvetica"
    bold = "Helvetica-Bold"
    for name, path in FONT_CANDIDATES:
        if path.exists():
            pdfmetrics.registerFont(TTFont(name, str(path)))
            regular = name
            break
    for name, path in BOLD_CANDIDATES:
        if path.exists():
            pdfmetrics.registerFont(TTFont(name, str(path)))
            bold = name
            break
    return regular, bold


def _money(value: float) -> str:
    return f"{round(value):,}".replace(",", " ") + " ₽"


def build_kp_pdf(
    path: str | Path,
    *,
    client: str,
    variants: list[Variant],
    company: dict,
    validity_days: int = 14,
    options_text: list[str] | None = None,
    conditions: list[str] | None = None,
    images: list[str] | None = None,
) -> str:
    """Собрать PDF; возвращает путь к файлу."""
    regular, bold = _register_fonts()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "KPTitle", parent=styles["Title"], fontName=bold, fontSize=20,
        leading=24, textColor=colors.HexColor("#1d2330"),
    )
    subtitle = ParagraphStyle(
        "KPSubtitle", parent=styles["Normal"], fontName=regular, fontSize=10,
        leading=14, textColor=colors.HexColor("#5b6576"),
    )
    body = ParagraphStyle(
        "KPBody", parent=styles["Normal"], fontName=regular, fontSize=9.5,
        leading=13, textColor=colors.HexColor("#1d2330"),
    )
    small = ParagraphStyle(
        "KPSmall", parent=body, fontSize=8, leading=11,
        textColor=colors.HexColor("#5b6576"),
    )

    document = SimpleDocTemplate(
        str(target), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title="Коммерческое предложение",
        author=str(company.get("name") or "ПРОМЕБЕЛЬ"),
    )
    story = [
        Paragraph(escape(str(company.get("name") or "ПРОМЕБЕЛЬ")), title),
        Paragraph(escape(str(company.get("tagline") or "")), subtitle),
        Spacer(1, 5 * mm),
        Paragraph(
            f"Коммерческое предложение от {date.today():%d.%m.%Y} "
            f"для {escape(client or 'клиента')}",
            body,
        ),
        Paragraph(
            f"Действует {int(validity_days)} дней. Цены в рублях, "
            "округление до рубля.",
            small,
        ),
        Spacer(1, 6 * mm),
        Paragraph("Варианты комплектации", ParagraphStyle(
            "KPSection", parent=body, fontName=bold, fontSize=13, leading=16,
        )),
        Spacer(1, 3 * mm),
    ]

    rows = [["Вариант", "Что входит", "Наличные", "Безнал"]]
    for variant in variants:
        rows.append([
            Paragraph(escape(variant.name), body),
            Paragraph(escape(variant.materials_text or "—"), small),
            Paragraph(_money(variant.final_cash), body),
            Paragraph(_money(variant.final_noncash), body),
        ])
    table = Table(rows, colWidths=[30 * mm, 85 * mm, 27 * mm, 27 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d2330")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), bold),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d6dce6")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f5f7")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)

    labels = {
        "lower_base": "Нижняя база",
        "lower_oven": "Нижняя база под духовку",
        "lower_drawers": "Нижняя база с ящиками",
        "lower_sink": "Нижняя база под мойку",
        "upper_base": "Верхний модуль",
        "upper_glass": "Верхний шкаф со стеклом",
        "upper": "Верхний шкаф",
        "tall_fridge": "Высокий шкаф",
        "penal": "Пенал",
        "wardrobe": "Шкаф",
        "table": "Стол",
        "counter": "Стойка",
        "open_unit": "Открытая тумба",
        "shelf_unit": "Стеллаж",
        "column": "Колонна",
        "tumbler": "Тумба",
        "corner": "Угловой модуль",
    }
    for number, variant in enumerate(variants, start=1):
        story += [
            Spacer(1, 5 * mm),
            Paragraph(
                f"Вариант {number}. {escape(str(variant.name))}",
                ParagraphStyle(
                    f"KPVariant{number}", parent=body,
                    fontName=bold, fontSize=12, leading=15,
                ),
            ),
            Paragraph(
                escape(str(variant.description or "")), small
            ),
            Paragraph(
                escape(str(variant.materials_text or "")), small
            ),
        ]
        modules = getattr(variant, "modules", None) or []
        if modules:
            rows = [[
                "Модуль", "Размеры, мм", "Корпусов",
                "Двери", "Ящики",
            ]]
            for module in modules:
                facades = module.get("facades") or {}
                drawers = module.get("drawers") or {}
                rows.append([
                    labels.get(
                        str(module.get("type")),
                        str(module.get("type") or "модуль"),
                    ),
                    (
                        f"{module.get('width', 0)}×"
                        f"{module.get('depth', 0)}×"
                        f"{module.get('height', 0)}"
                    ),
                    str(module.get("quantity", 1)),
                    str(facades.get("count", 0)
                        if isinstance(facades, dict) else 0),
                    str(drawers.get("count", 0)
                        if isinstance(drawers, dict) else 0),
                ])
            composition = Table(
                rows,
                colWidths=[45 * mm, 40 * mm, 22 * mm, 20 * mm, 20 * mm],
            )
            composition.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d2330")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), bold),
                ("FONTNAME", (0, 1), (-1, -1), regular),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.35,
                 colors.HexColor("#d6dce6")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]))
            story.append(Spacer(1, 2 * mm))
            story.append(composition)
        price_rows = [
            [
                "Стоимость при наличной оплате",
                _money(variant.final_cash),
            ],
            [
                "Стоимость при оплате безналом",
                _money(variant.final_noncash),
            ],
        ]
        price_table = Table(
            price_rows, colWidths=[115 * mm, 45 * mm]
        )
        price_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (0, -1), regular),
            ("FONTNAME", (1, 0), (1, 0), bold),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("BACKGROUND", (0, 0), (-1, 0),
             colors.HexColor("#f4f5f7")),
            ("GRID", (0, 0), (-1, -1), 0.35,
             colors.HexColor("#d6dce6")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(Spacer(1, 2 * mm))
        story.append(price_table)

    if options_text:
        story += [Spacer(1, 5 * mm), Paragraph("Дополнительно", body)]
        for option in options_text:
            story.append(Paragraph(f"• {escape(str(option))}", small))

    for image_path in (images or [])[:6]:
        source = Path(image_path)
        if not source.exists():
            continue
        try:
            story += [Spacer(1, 4 * mm), Image(str(source), width=165 * mm, height=110 * mm,
                                               kind="proportional")]
        except Exception:  # noqa: BLE001 — битая картинка не должна ломать КП
            logger.warning("Картинка КП пропущена: %s", source)
            continue

    if conditions:
        story += [Spacer(1, 5 * mm), Paragraph("Условия", body)]
        for condition in conditions:
            story.append(
                Paragraph(f"• {escape(str(condition))}", small)
            )

    story += [
        Spacer(1, 8 * mm),
        Paragraph(
            "Коммерческое предложение действительно при указанных сроках. "
            "Итоговая стоимость фиксируется в договоре.",
            small,
        ),
    ]

    document.build(story)
    return str(target)
