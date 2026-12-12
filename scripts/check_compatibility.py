"""Проверка совместимости комплектующих по JSON-описанию проекта.

Пример:
    .\\venv\\Scripts\\python.exe scripts\\check_compatibility.py project.json

Формат:
{
  "led": {"length_m": 6, "strip_voltage": 24, "psu_voltage": 24,
          "psu_watt": 100, "psu_count": 1},
  "modules": [
    {"facades": {"count": 2}, "door_height_mm": 1900,
     "door_weight_kg": 9, "hinge_count": 4}
  ]
}
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.services.compatibility import check_project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Совместимость комплектующих")
    parser.add_argument("project", help="JSON с led/modules")
    args = parser.parse_args(argv)
    path = Path(args.project)
    if not path.is_file():
        print(f"Нет файла: {path}")
        return 1
    report = check_project(json.loads(path.read_text(encoding="utf-8-sig")))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
