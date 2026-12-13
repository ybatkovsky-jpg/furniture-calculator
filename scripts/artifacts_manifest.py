"""P2: манифест актуальности артефактов испытаний."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    "temp/technological_check.json",
    "temp/variants_check.json",
    "temp/semi_auto_design.json",
    "temp/performance.json",
    "temp/reconstruction_supplement.json",
    "temp/nesting_benchmark.json",
    "temp/led_compatibility.json",
    "temp/e2e_price_design.json",
    "temp/auto_standard.json",
    "docs/module_library_2026-12-13.json",
    "docs/project_passports_2026-12-13.json",
    "docs/core_acceptance_2026-12-13.md",
]


def main() -> int:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    hashes = {}
    missing = []
    for name in FILES:
        path = ROOT / name
        if not path.exists():
            missing.append(name)
            continue
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    payload = {
        "commit": commit,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "files": hashes,
        "missing": missing,
        "fresh": not missing and bool(commit),
    }
    (ROOT / "temp" / "artifacts_manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["fresh"] else 1


if __name__ == "__main__":
    sys.exit(main())
