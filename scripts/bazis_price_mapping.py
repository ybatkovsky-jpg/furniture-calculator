"""P0-04: классификация несопоставленных позиций БАЗИС."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path


def classify(item: dict) -> tuple[str, str]:
    if "hardware" in item:
        name = str(item["hardware"]).casefold()
        if "евровинт" in name:
            return "MATCHED", "Конфирмат 7×50"
        if "петл" in name:
            if any(word in name for word in ("плечо", "чашка", "планка", "поворот")):
                return "NOT_A_SYSTEM", "компонент петли, не комплект"
            return "AMBIGUOUS", "нужен бренд/артикул петли"
        if "ручк" in name:
            return "NO_PRICE", "ручка-скоба отсутствует в прайсе"
        if "опор" in name or "газлифт" in name:
            return "NO_PRICE", "нет точной позиции прайса"
        if "ящик" in name or "короб" in name:
            return "NOT_A_SYSTEM", "деталь ящика, не ящичная система"
        return "AMBIGUOUS", "нет однозначной позиции"
    if "hinge_component" in item:
        return "NOT_A_SYSTEM", "компонент петли"
    if "drawer_component" in item:
        return "NOT_A_SYSTEM", "компонент/корпус ящика"
    if "profile" in item:
        return "NO_PRICE", "профиль/хром без позиции прайса"
    if "material" in item:
        if "ST/38" in item["material"]:
            return "UNIT_ISSUE", "столешница: прайс за штуку, модель даёт м²"
        if "KB/120" in item["material"]:
            return "NOT_A_SYSTEM", "короб ящика, не система"
    return "AMBIGUOUS", "требуется ручное сопоставление"


def clean(value: object) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()


def main() -> int:
    data = json.loads(Path("docs/bazis/cost_partial.json").read_text(encoding="utf-8"))
    rows = []
    for item in data.get("missing") or []:
        status, reason = classify(item)
        label = clean(
            item.get("hardware")
            or item.get("hinge_component")
            or item.get("drawer_component")
            or item.get("profile")
            or item.get("material")
            or "?"
        )
        rows.append(
            {
                "position": label,
                "objects": item.get("objects", ""),
                "material": clean(item.get("material", "")),
                "status": status,
                "reason": reason,
            }
        )
    counts = Counter(row["status"] for row in rows)
    Path("docs/bazis/PRICE_MAPPING.csv").write_text(
        "position,objects,material,status,reason\n"
        + "\n".join(
            f'"{row["position"]}",{row["objects"]},"{row["material"]}",{row["status"]},"{row["reason"]}"'
            for row in rows
        ),
        encoding="utf-8-sig",
    )
    Path("docs/bazis/PRICE_MAPPING.md").write_text(
        "# Сопоставление позиций БАЗИС с прайсом\n\n"
        f"Всего: **{len(rows)}**. " + ", ".join(f"{key}: {value}" for key, value in counts.items())
        + "\n\n"
        + "\n".join(
            f"- {row['position']} — **{row['status']}**: {row['reason']}"
            for row in rows
        ),
        encoding="utf-8",
    )
    print(json.dumps(dict(counts), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
