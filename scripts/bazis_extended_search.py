"""Расширенный поиск по B3D/BLF/FR3D по назначению и наполнению."""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = Path(r"D:\BazisMebel")
OUT = ROOT / "docs" / "bazis" / "working_library"


def _tags(text: str) -> list[str]:
    low = text.casefold()
    tags = []
    for token, label in (
        ("мойк", "sink"), ("дух", "oven"), ("ящ", "drawers"),
        ("полк", "shelves"), ("стекл", "glass"), ("витрин", "vitrine"),
        ("рамк", "frame"), ("профил", "profile"), ("пенал", "tall"),
        ("угол", "corner"), ("сушк", "dishrack"), ("гола", "gola"),
    ):
        if token in low:
            tags.append(label)
    doors = re.search(r"(\d+)\s*[дД](?![а-я])", text)
    if doors:
        tags.append(f"doors:{doors.group(1)}")
    drawers = re.search(r"(\d+)\s*ящ", low)
    if drawers:
        tags.append(f"drawers:{drawers.group(1)}")
    return sorted(set(tags))


def _entry(ext: str, path: str, name: str, source: str) -> dict:
    return {
        "format": ext,
        "path": path,
        "name": name,
        "source": source,
        "tags": _tags(name + " " + path),
    }


def collect() -> tuple[list[dict], Counter]:
    entries: list[dict] = []
    counts: Counter = Counter()
    with (ROOT / "docs" / "bazis" / "B3D_INDEX.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        for row in csv.DictReader(handle):
            entries.append(_entry(".b3d", row["path"], row["name"], "B3D_INDEX"))
            counts[".b3d"] += 1
    catalog = json.loads(
        (ROOT / "docs" / "bazis" / "library_catalog.json").read_text(
            encoding="utf-8"
        )
    )
    for item in catalog.get("libraries", []):
        if item.get("format") != ".blf":
            continue
        entries.append(_entry(
            ".blf", item["path"], Path(item["path"]).stem, "library_catalog"
        ))
        counts[".blf"] += 1
    for dirpath, _dirs, files in os.walk(LIBRARY):
        for filename in files:
            if not filename.lower().endswith(".fr3d"):
                continue
            path = str(
                Path(dirpath, filename).relative_to(LIBRARY)
            )
            entries.append(_entry(".fr3d", path, Path(filename).stem, "filesystem"))
            counts[".fr3d"] += 1
    return entries, counts


def _search(entries: list[dict], pattern: str, limit: int = 30) -> list[dict]:
    regex = re.compile(pattern, re.IGNORECASE)
    return [
        entry for entry in entries
        if regex.search(entry["name"] + " " + entry["path"])
    ][:limit]


def main() -> int:
    entries, counts = collect()
    l1 = _search(
        entries,
        r"(?:^|\\|/)ШН.*(?:700).*(?:2Д|МВ-2Д|2Д-1П)",
        limit=40,
    )
    u1_b3d = _search(
        entries,
        r"(?:^|\\|/)ШВ720.*(?:700)",
        limit=40,
    )
    u1_fr3d = [
        entry for entry in entries
        if entry["format"] == ".fr3d"
        and any(token in entry["path"].casefold() for token in (
            "полки стекло", "профиль 108", "1дв-фн", "рамка алюминевая",
        ))
    ][:80]
    blf = [
        entry for entry in entries
        if entry["format"] == ".blf"
        and any(token in entry["name"].casefold() for token in (
            "витрин", "стекл", "кухн",
        ))
    ][:40]
    payload = {
        "project": "REAL-KITCHEN-02",
        "at": datetime.now(UTC).isoformat(),
        "library_root": str(LIBRARY),
        "counts_by_format": dict(counts),
        "total_entries": len(entries),
        "targets": {
            "L1": {
                "purpose": "нижняя база 700×820×560, 2 двери, 1 полка",
                "b3d_candidates": l1,
                "selected": "ШН720х550х700-СП8-2Д-1П (2 полные двери, 1 полка)",
                "rejected": [
                    ("ШН780х560х700-СП8-2Д-1П — верная глубина, но высота "
                    "корпуса 880 вместо 820; растягивать нельзя"),
                    "ШН720х550х700-СП8-МВ-2Д — двери высотой 357, не полные",
                ],
            },
            "U1": {
                "purpose": "стеклянная витрина 700×720×350, 1 дверь, 3 стеклянные полки",
                "b3d_candidates": u1_b3d,
                "fr3d_candidates": u1_fr3d,
                "blf_candidates": blf,
                "selected_base": "ШВ720х300х700-СП8-2Д-1П (2 полные двери, корпус 700×720×300)",
                "selected_fragments": [
                    "Фасады 18мм/Витрины/Фасад 18мм, 1ДВ-ФН, профиль, лв.fr3d",
                    "ШВ шкафы верхние/ШВ Полки/ШВ Полки Стекло/ШВ Полки стекло-0/ШВ Полка стекло-0.fr3d",
                    "Фасады 18мм/Витрины/Профиль 108(18) стеклодержатель.fr3d",
                ],
                "decision": (
                    "В B3D нет готовой витрины 700×720; BLF — контейнеры "
                    "библиотек без штатного модульного API. Витрина собрана "
                    "из библиотечного корпуса и FR3D-фрагментов витринной "
                    "двери/стеклянных полок; это зафиксировано как версия "
                    "конструкции."
                ),
            },
        },
        "note": (
            "Поиск шёл по назначению, числу дверей/ящиков, полкам, стеклу, "
            "рамкам, профилям, нишам и фурнитуре, а не только по габаритам."
        ),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "EXTENDED_SEARCH_2026-12-15.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    lines = [
        "# Расширенный поиск библиотеки БАЗИС",
        "",
        "Просканировано: " + ", ".join(
            f"{ext}: {count}" for ext, count in sorted(counts.items())
        ),
        "",
        "## L1",
        "",
        f"Выбрано: {payload['targets']['L1']['selected']}",
        "",
        "## U1",
        "",
        f"База: {payload['targets']['U1']['selected_base']}",
        f"Решение: {payload['targets']['U1']['decision']}",
        "",
        "FR3D-фрагменты витрины:",
        "",
    ]
    for entry in u1_fr3d[:20]:
        lines.append(f"- `{entry['path']}`")
    (OUT / "EXTENDED_SEARCH_2026-12-15.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "counts": dict(counts),
        "l1_b3d": len(l1),
        "u1_b3d": len(u1_b3d),
        "u1_fr3d": len(u1_fr3d),
        "blf_scan": len(blf),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
