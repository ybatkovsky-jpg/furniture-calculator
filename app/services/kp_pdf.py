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
    PageBreak,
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
    variant_images: dict[str, str] | None = None,
    order_id: str = "",
    snapshot_id: str = "",
    preliminary: bool = False,
) -> str:
    """Собрать PDF; возвращает путь к файлу."""
    if variant_images is not None:
        return _build_kp_pdf_premium(
            path,
            client=client,
            variants=variants,
            company=company,
            validity_days=validity_days,
            conditions=conditions,
            variant_images=variant_images,
            order_id=order_id,
            snapshot_id=snapshot_id,
            preliminary=preliminary,
        )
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
        topMargin=32 * mm, bottomMargin=20 * mm,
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
            ("FONTNAME", (0, 0), (-1, -1), regular),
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

    def header(canvas, doc):
        _premium_header_footer(
            canvas, doc, company, regular, bold
        )

    document.build(story, onFirstPage=header, onLaterPages=header)
    return str(target)


def _image_flowable(path: str, width_mm: float):
    from PIL import Image as PILImage

    source = Path(path)
    with PILImage.open(source) as image:
        pixel_width, pixel_height = image.size
    target_width = width_mm * mm
    target_height = (
        target_width * pixel_height / pixel_width if pixel_width else target_width
    )
    return Image(str(source), width=target_width, height=target_height)


def _premium_header_footer(
    canvas,
    doc,
    company: dict,
    regular: str,
    bold: str,
):
    from reportlab.lib.pagesizes import A4

    width, height = A4
    canvas.saveState()
    logo_path = company.get("logo_path")
    if logo_path and Path(logo_path).is_file():
        canvas.drawImage(
            str(logo_path), 18 * mm, height - 25 * mm,
            width=20 * mm, height=20 * mm,
            preserveAspectRatio=True, mask="auto",
        )
    canvas.setFillColor(colors.HexColor("#2B2B2B"))
    canvas.setFont(bold, 10)
    canvas.drawString(43 * mm, height - 13 * mm, "ПРОМЕБЕЛЬ")
    canvas.setFont(regular, 7.5)
    canvas.setFillColor(colors.HexColor("#6B7484"))
    canvas.drawString(
        43 * mm, height - 18 * mm,
        "качество и индивидуальность",
    )
    contact = " · ".join(
        value for value in (
            str(company.get("phone") or ""),
            str(company.get("email") or ""),
        ) if value
    )
    canvas.drawRightString(width - 18 * mm, height - 14 * mm, contact)
    canvas.setStrokeColor(colors.HexColor("#C79A3B"))
    canvas.setLineWidth(0.8)
    canvas.line(18 * mm, height - 27 * mm, width - 18 * mm, height - 27 * mm)
    canvas.setFont(regular, 7.5)
    canvas.setFillColor(colors.HexColor("#6B7484"))
    canvas.drawString(18 * mm, 11 * mm, "Предложение для клиента")
    canvas.drawRightString(
        width - 18 * mm, 11 * mm, f"стр. {doc.page}"
    )
    canvas.restoreState()


def _premium_footer_only(canvas, doc, regular: str):
    from reportlab.lib.pagesizes import A4

    width, _height = A4
    canvas.saveState()
    canvas.setFont(regular, 7.5)
    canvas.setFillColor(colors.HexColor("#6B7484"))
    canvas.drawString(18 * mm, 11 * mm, "ПРОМЕБЕЛЬ · коммерческое предложение")
    canvas.drawRightString(width - 18 * mm, 11 * mm, f"стр. {doc.page}")
    canvas.restoreState()


def _build_kp_pdf_premium(
    path: str | Path,
    *,
    client: str,
    variants: list[Variant],
    company: dict,
    validity_days: int,
    conditions: list[str] | None,
    variant_images: dict[str, str],
    order_id: str,
    snapshot_id: str,
    preliminary: bool,
) -> str:
    """Премиальный PDF: обложка, страница на вариант, приложение."""
    logo_path = company.get("logo_path")
    if not logo_path or not Path(logo_path).is_file():
        raise FileNotFoundError(
            "Оригинальный логотип не найден — фирменное КП не формируется"
        )
    regular, bold = _register_fonts()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "KPPremiumTitle", parent=styles["Title"], fontName=bold,
        fontSize=28, leading=32, textColor=colors.HexColor("#2B2B2B"),
        alignment=1, spaceAfter=6 * mm,
    )
    subtitle = ParagraphStyle(
        "KPPremiumSub", parent=styles["Normal"], fontName=regular,
        fontSize=13, leading=18, textColor=colors.HexColor("#A9825B"),
        alignment=1, spaceAfter=3 * mm,
    )
    body = ParagraphStyle(
        "KPPremiumBody", parent=styles["Normal"], fontName=regular,
        fontSize=9.5, leading=14, textColor=colors.HexColor("#2B2B2B"),
    )
    small = ParagraphStyle(
        "KPPremiumSmall", parent=body, fontSize=8, leading=11,
        textColor=colors.HexColor("#6B7484"),
    )
    heading = ParagraphStyle(
        "KPPremiumHeading", parent=body, fontName=bold,
        fontSize=18, leading=22, textColor=colors.HexColor("#2B2B2B"),
        spaceAfter=4 * mm,
    )
    subheading = ParagraphStyle(
        "KPPremiumSubheading", parent=body, fontName=bold,
        fontSize=11, leading=14, textColor=colors.HexColor("#A9825B"),
        spaceBefore=3 * mm, spaceAfter=2 * mm,
    )

    story: list = []
    story += [
        Spacer(1, 4 * mm),
        _image_flowable(str(logo_path), 55),
        Spacer(1, 6 * mm),
        Paragraph("КОММЕРЧЕСКОЕ ПРЕДЛОЖЕНИЕ", title),
        Paragraph(
            f"для {escape(client or 'клиента')} · {date.today():%d.%m.%Y}",
            subtitle,
        ),
    ]
    if preliminary:
        story += [
            Paragraph(
                "ПРЕДВАРИТЕЛЬНОЕ ПРЕДЛОЖЕНИЕ",
                ParagraphStyle(
                    "KPPrelim", parent=body, fontName=bold,
                    fontSize=11, leading=15,
                    textColor=colors.HexColor("#A61B1B"),
                    alignment=1, spaceAfter=3 * mm,
                ),
            ),
            Paragraph(
                "Часть закупочных позиций не подтверждена; суммы ниже "
                "являются диагностическими и фиксируются после "
                "подтверждения. Это не окончательная цена.",
                ParagraphStyle(
                    "KPPrelimNote", parent=small, alignment=1,
                    spaceAfter=4 * mm,
                ),
            ),
        ]
    story += [
        Spacer(1, 4 * mm),
        Paragraph(
            f"Заказ: {escape(order_id or '—')} · "
            f"снимок: {escape(snapshot_id or '—')}",
            ParagraphStyle(
                "KPCoverMeta", parent=small, alignment=1,
            ),
        ),
        Spacer(1, 5 * mm),
    ]
    hero_path = next(
        (
            variant_images.get(variant.id)
            for variant in variants
            if variant_images.get(variant.id)
        ),
        None,
    )
    if hero_path and Path(hero_path).is_file():
        story.append(_image_flowable(hero_path, 150))
    story.append(PageBreak())

    story += [Paragraph("Сравнение комплектаций", heading)]
    rows = [["Вариант", "Материалы", "Наличные", "Безнал"]]
    for variant in variants:
        price_cash = _money(variant.final_cash)
        price_noncash = _money(variant.final_noncash)
        if preliminary or not variant.can_issue_kp:
            price_cash = f"Предварительно · {price_cash}"
            price_noncash = f"Предварительно · {price_noncash}"
        rows.append([
            Paragraph(escape(variant.name), body),
            Paragraph(escape(variant.materials_text or "—"), small),
            Paragraph(escape(price_cash), body),
            Paragraph(escape(price_noncash), body),
        ])
    table = Table(rows, colWidths=[32 * mm, 77 * mm, 29 * mm, 29 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B2B2B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), bold),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D8DEE9")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white, colors.HexColor("#F4F1EC"),
        ]),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph(
        "Одинаковая геометрия и состав корпусов; варианты отличаются "
        "материалами, фасадами, кромкой и фурнитурой.", small,
    ))

    for number, variant in enumerate(variants, start=1):
        image_path = variant_images.get(variant.id)
        if not image_path or not Path(image_path).is_file():
            raise FileNotFoundError(
                f"Нет визуализации для комплектации {variant.id or variant.name}"
            )
        story.append(PageBreak())
        story.append(
            Paragraph(
                f"Вариант {number}. {escape(variant.name)}", heading
            )
        )
        right = [
            Paragraph(
                f"ID комплектации: {escape(variant.id or '—')}<br/>"
                f"Снимок заказа: {escape(snapshot_id or '—')}",
                small,
            ),
            Spacer(1, 2 * mm),
            Paragraph(escape(variant.description or ""), body),
            Paragraph("Материалы", subheading),
            Paragraph(escape(variant.materials_text or "—"), body),
            Paragraph("Преимущества", subheading),
            Paragraph(
                "Единая проверенная геометрия B3D · материалы и "
                "фурнитура по спецификации · прозрачная цена наличными "
                "и безналом.", body,
            ),
            Spacer(1, 2 * mm),
        ]
        if preliminary or not variant.can_issue_kp:
            right.append(Paragraph(
                "Сумма предварительная: закупочные позиции требуют "
                "подтверждения.", small,
            ))
        price_rows = [
            ["Стоимость при наличной оплате", _money(variant.final_cash)],
            ["Стоимость при оплате безналом", _money(variant.final_noncash)],
        ]
        price_table = Table(price_rows, colWidths=[42 * mm, 28 * mm])
        price_table.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, -1), regular),
            ("FONTNAME", (1, 0), (1, 0), bold),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F4F1EC")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D8DEE9")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        right += [Paragraph("Стоимость", subheading), price_table]
        image = _image_flowable(str(image_path), 95)
        table = Table(
            [[image, right]], colWidths=[98 * mm, 67 * mm]
        )
        table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4 * mm),
        ]))
        story.append(table)

    story.append(PageBreak())
    story.append(Paragraph("Техническое приложение", heading))
    for number, variant in enumerate(variants, start=1):
        story.append(Paragraph(
            f"{number}. {escape(variant.name)} — "
            f"{escape(variant.id or '')}", subheading,
        ))
        rows = [["Модуль", "Размеры, мм", "Корпусов", "Двери", "Ящики"]]
        for module in variant.modules or []:
            facades = module.get("facades") or {}
            drawers = module.get("drawers") or {}
            rows.append([
                escape(str(module.get("type") or "модуль")),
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
            rows, colWidths=[35 * mm, 42 * mm, 22 * mm, 18 * mm, 18 * mm]
        )
        composition.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2B2B2B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), bold),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D8DEE9")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(composition)

    story += [
        PageBreak(),
        Paragraph("Условия", heading),
    ]
    for condition in conditions or []:
        story.append(Paragraph(f"• {escape(str(condition))}", body))
    story += [
        Spacer(1, 8 * mm),
        Paragraph(
            "Предложение действительно при указанных сроках. "
            "Итоговая стоимость фиксируется в договоре.",
            small,
        ),
    ]

    document = SimpleDocTemplate(
        str(target), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=32 * mm, bottomMargin=20 * mm,
        title="Коммерческое предложение",
        author=str(company.get("name") or "ПРОМЕБЕЛЬ"),
    )

    def first(canvas, doc):
        _premium_footer_only(canvas, doc, regular)

    def later(canvas, doc):
        _premium_header_footer(
            canvas, doc, company, regular, bold
        )

    document.build(
        story, onFirstPage=first, onLaterPages=later
    )
    return str(target)
