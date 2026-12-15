"""Визуализация снимка комплектации библиотечного заказа (SVG)."""

from __future__ import annotations

import html
from pathlib import Path

_BODY_COLOR = {
    "base": "#d8c7a4",
    "standard": "#c69a68",
    "comfort": "#d6d6d6",
}
_FACADE_COLOR = {
    "base": "#f4f1e8",
    "standard": "#dfe8ec",
    "comfort": "#ffffff",
}
_GLASS_COLOR = "#9dcedd"
_EDGE_COLOR = "#6b6b6b"
_SCALE = 0.105
_GAP = 90


def _panel_kind(panel: dict) -> str:
    material = str(panel.get("material") or "").casefold()
    name = str(panel.get("name") or "").casefold()
    if "стекл" in material or "gls/" in material or "стекло" in name:
        return "glass"
    if (
        "фасад" in material or "evogloss" in material or "акрил" in material
        or "дверь" in name or "витрина" in name or "фасад" in name
    ):
        return "facade"
    return "body"


def render_order_svg(
    trees: dict[str, dict],
    tier_key: str,
    tier_name: str,
    output_path: Path,
    *,
    module_order: list[str] | tuple[str, ...] | None = None,
    project_name: str = "REAL-KITCHEN-02",
    purchase_known: float | None = None,
    final_cash: float | None = None,
) -> str:
    """Нарисовать фронтальный вид восьми модулей; вернуть SVG-строку."""
    modules = []
    cursor = 0.0
    for module_id in (module_order or list(trees.keys())):
        panels = [
            panel for panel in (trees.get(module_id, {}).get("panels") or [])
            if panel.get("bounds") and panel.get("w") and panel.get("h")
        ]
        if not panels:
            continue
        x_min = min(panel["bounds"]["min"][0] for panel in panels)
        y_min = min(panel["bounds"]["min"][1] for panel in panels)
        y_max = max(panel["bounds"]["max"][1] for panel in panels)
        width = max(panel["bounds"]["max"][0] for panel in panels) - x_min
        height = y_max - y_min
        modules.append({
            "id": module_id,
            "panels": panels,
            "x_min": x_min, "y_min": y_min, "source_height": height,
            "x": cursor, "width": width, "height": height,
        })
        cursor += width + _GAP
    if not modules:
        raise ValueError("нет панелей для визуализации")

    max_height = max(module["height"] for module in modules)
    total_width = max(320.0, cursor - _GAP)
    drawing_height = max_height * _SCALE
    header = 92
    footer = 72
    margin = 24
    svg_width = total_width * _SCALE + margin * 2
    svg_height = header + drawing_height + footer + margin
    parts = [
        (f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_width:.0f}" '
        f'height="{svg_height:.0f}" viewBox="0 0 {svg_width:.0f} {svg_height:.0f}">'),
        '<rect width="100%" height="100%" fill="#fafaf8"/>',
        (f'<text x="{margin}" y="30" font-family="Arial, sans-serif" '
        f'font-size="20" font-weight="700" fill="#202020">'
        f'{html.escape(project_name)} · {html.escape(tier_name)}</text>'),
    ]
    legend_y = 54
    legend = [
        ("Корпус", _BODY_COLOR.get(tier_key, "#d8c7a4")),
        ("Фасад", _FACADE_COLOR.get(tier_key, "#f4f1e8")),
        ("Стекло", _GLASS_COLOR),
    ]
    legend_x = margin
    for label, color in legend:
        parts.append(
            f'<rect x="{legend_x}" y="{legend_y}" width="16" height="12" '
            f'fill="{color}" stroke="#555" stroke-width="0.5"/>'
        )
        parts.append(
            f'<text x="{legend_x + 22}" y="{legend_y + 11}" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#333">'
            f'{label}</text>'
        )
        legend_x += 92
    if purchase_known is not None and final_cash is not None:
        parts.append(
            f'<text x="{svg_width - margin}" y="65" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#333">'
            f'закупка известно: {purchase_known:,.0f} ₽ · '
            f'итог: {final_cash:,.0f} ₽</text>'.replace(",", " ")
        )

    baseline = header + drawing_height
    for module in modules:
        x_off = margin + module["x"] * _SCALE
        for panel in module["panels"]:
            bounds = panel["bounds"]
            x = x_off + (bounds["min"][0] - module["x_min"]) * _SCALE
            y = baseline - (bounds["max"][1] - module["y_min"]) * _SCALE
            w = (bounds["max"][0] - bounds["min"][0]) * _SCALE
            h = (bounds["max"][1] - bounds["min"][1]) * _SCALE
            if w <= 0.15 or h <= 0.15:
                continue
            kind = _panel_kind(panel)
            color = {
                "glass": _GLASS_COLOR,
                "facade": _FACADE_COLOR.get(tier_key, "#f4f1e8"),
                "body": _BODY_COLOR.get(tier_key, "#d8c7a4"),
            }[kind]
            parts.append(
                f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" '
                f'height="{h:.2f}" fill="{color}" fill-opacity="0.82" '
                f'stroke="{_EDGE_COLOR}" stroke-width="0.35"/>'
            )
        parts.append(
            f'<text x="{x_off + module["width"] * _SCALE / 2:.1f}" '
            f'y="{baseline + 18}" text-anchor="middle" '
            f'font-family="Arial, sans-serif" font-size="12" '
            f'font-weight="700" fill="#222">{module["id"]}</text>'
        )
    parts.append(
        f'<text x="{margin}" y="{baseline + 42}" '
        f'font-family="Arial, sans-serif" font-size="10" fill="#666">'
        f'Фронтальный вид по B3D-панелям. Снимок относится к '
        f'{html.escape(tier_name)}; раскрой и финансы — в JSON-снимке.</text>'
    )
    parts.append("</svg>")
    svg = "\n".join(parts)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(svg, encoding="utf-8")
    return svg


__all__ = ["render_order_svg"]
