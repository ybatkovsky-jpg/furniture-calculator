"""Короткий перечень действительно недостающих данных по трём сметам.

Повторяющиеся CAD-объекты сворачиваются в одну потребность. Это не отчёт
по каждому объекту: цель — список того, что нужно получить у технолога,
поставщика или конструктора.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _source_name(source: object) -> str:
    return str(source or "").split("\r")[0].split("\n")[0].strip()


def _clean_source(source: object) -> str:
    return " ".join(_source_name(source).casefold().split())


def build_shortlist(tiers: list[dict]) -> list[dict]:
    buckets: dict[str, dict] = {}

    def bucket(key: str, title: str, action: str) -> dict:
        if key not in buckets:
            buckets[key] = {
                "key": key, "title": title, "action": action,
                "tiers": set(), "refs": set(), "sources": set(),
                "articles": set(), "reasons": set(),
            }
        return buckets[key]

    for tier in tiers:
        tier_key = str(tier.get("tier") or "")
        for missing in tier.get("missing") or []:
            source = str(missing.get("source") or "")
            name = _source_name(source)
            folded = " ".join(str(source or "").casefold().split())
            reason = str(missing.get("reason") or "")
            refs = {str(ref) for ref in missing.get("source_refs") or []}
            if reason == "no_compatible_tier_material" and "лдсп" in folded:
                item = bucket(
                    "ldsp16",
                    "ЛДСП корпуса 16 мм: подтвердить толщину/формат и разделить "
                    "позиции 16/32 мм",
                    "получить от поставщика толщину, формат и цену; не "
                    "подставлять цену 32-мм плиты в 16-мм корпус",
                )
            elif reason == "edge_dimensions_unverified" and "k04x43" in folded:
                item = bucket(
                    "edge43",
                    "Кромка 43×0,4 мм (K04x43): нет цены/совместимой позиции",
                    "активировать отдельную позицию 43×0,4 мм и запросить цену; "
                    "не заменять кромкой 19 мм",
                )
            elif reason == "material_identity_missing" and "ldvp" in folded:
                item = bucket(
                    "ldvp04",
                    "ЛДВП 4 мм (LDVP/04): нет подтверждённой позиции прайса",
                    "добавить/найти позицию ЛДВП 4 мм с ценой и форматом",
                )
            elif (
                reason == "no_exact_price_match"
                and ("столешниц" in folded or "st/38" in folded)
            ):
                item = bucket(
                    "countertop38",
                    "Столешница 38 мм (ST/38): цена есть в шт, CAD даёт м²",
                    "разделить позицию на фиксированный размер (шт) и рез по "
                    "размеру (м²), подтвердить единицу и цену",
                )
            elif reason == "edge_list_unverified":
                item = bucket(
                    "edgelists",
                    "Списки кромок для 5 стенок не подтверждены",
                    "технологу передать фактические торцы/кромки этих деталей",
                )
            elif reason == "profile_candidate":
                item = bucket(
                    "profiles",
                    "Профили/панели без подтверждённой закупочной классификации",
                    "подтвердить, что это профиль, а не ЛДСП; указать позицию "
                    "прайса или признать не закупаемым",
                )
            elif reason == "hardware_purchase_quantity_unverified":
                if "евровинт" in folded:
                    kind = "евровинты"
                elif "уголок" in folded:
                    kind = "уголки"
                elif "демпфер" in folded:
                    kind = "демпферы"
                elif "газлифт" in folded or "подъем" in folded or "подъём" in folded:
                    kind = "газлифты"
                elif "опора" in folded:
                    kind = "опоры"
                else:
                    kind = "прочая фурнитура"
                item = buckets.setdefault(
                    "hardware_quantities",
                    {
                        "key": "hardware_quantities",
                        "title": "Количество крепежа и фурнитуры: "
                                 "евровинты, уголки, демпферы, газлифты, опоры",
                        "action": "технологу подтвердить структурное количество "
                                  "поузловым расчётом; CAD-листья не являются "
                                  "закупочным количеством",
                        "tiers": set(), "refs": set(), "sources": set(),
                        "articles": set(), "reasons": set(),
                        "subtypes": set(),
                    },
                )
                item["subtypes"].add(kind)
            elif reason in (
                "drawer_system_width_unverified",
                "drawer_system_geometry_unverified",
            ):
                item = bucket(
                    "drawer_dims",
                    "Системы ящиков: нет фактических монтажных размеров",
                    "заполнить паспортные наружные габариты (Ш×В×Г), ширину "
                    "серии и тип установки для позиций прайса",
                )
            else:
                item = bucket(
                    f"other:{reason}:{_clean_source(source)}",
                    f"{name or 'позиция'} — {reason}",
                    "уточнить недостающие данные",
                )
            item["tiers"].add(tier_key)
            item["refs"].update(refs)
            item["sources"].add(name)
            item["reasons"].add(reason)
        # Паспорт петли проверяется отдельно от количества.
        hinge = (tier.get("selections") or {}).get("hinges") or {}
        if hinge.get("article"):
            item = buckets.setdefault(
                "hinge_specs",
                {
                    "key": "hinge_specs",
                    "title": "Петли: нет подтверждённых характеристик для "
                             "проверки массы, материала, типа открывания",
                    "action": "запросить паспорт производителя: max_door_mass_kg, "
                              "mount, door_material, opening_angle_deg, "
                              "производитель; без них совместимость unverified",
                    "tiers": set(), "refs": set(), "sources": set(),
                    "articles": set(), "reasons": set(),
                },
            )
            item["tiers"].add(tier_key)
            item["articles"].add(str(hinge["article"]))

    result = []
    for item in buckets.values():
        result.append({
            "key": item["key"],
            "title": item["title"],
            "action": item["action"],
            "affects_tiers": sorted(part for part in item["tiers"] if part),
            "cad_object_count": (
                len(item["sources"])
                if item["key"] == "hardware_quantities"
                else len(item["refs"])
            ),
            "unique_sources": (
                sorted(item.get("subtypes") or ())
                if item["key"] == "hardware_quantities"
                else sorted(item["sources"])
            ),
            "articles": sorted(item["articles"]),
            "reasons": sorted(item["reasons"]),
        })
    return result


def render_markdown(items: list[dict]) -> str:
    lines = [
        "# Короткий перечень действительно недостающих данных",
        "",
        "Повторяющиеся CAD-объекты свёрнуты в одну потребность; "
        "`CAD-объектов` — число уникальных ссылок, а не строк отчёта.",
        "",
        "| № | Что отсутствует | Что сделать | Комплектации | CAD-объектов |",
        "|---:|---|---|---|---:|",
    ]
    for index, item in enumerate(items, 1):
        lines.append(
            f"| {index} | {item['title']} | {item['action']} | "
            f"{', '.join(item['affects_tiers']) or '—'} | "
            f"{item['cad_object_count']} |"
        )
    lines.append("")
    lines.append("## По артикулам")
    lines.append("")
    for item in items:
        if item["articles"]:
            lines.append(
                f"- {item['title']}: "
                + ", ".join(f"`{article}`" for article in item["articles"])
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tiers", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    tiers = json.loads(args.tiers.read_text(encoding="utf-8"))
    items = build_shortlist(tiers)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "BAZIS_MISSING_DATA_SHORT.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out_dir / "BAZIS_MISSING_DATA_SHORT.md").write_text(
        render_markdown(items), encoding="utf-8"
    )
    print(f"needs={len(items)} out={args.out_dir}")


if __name__ == "__main__":
    main()
