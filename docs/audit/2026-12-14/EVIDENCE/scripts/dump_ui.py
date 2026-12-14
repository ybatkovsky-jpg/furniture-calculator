"""Снимки фактического HTML интерфейса (без запуска внешнего сервера)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TMP_DB = ROOT / "_audit_work" / "2026-12-14" / "tmp_ui.db"
if TMP_DB.exists():
    TMP_DB.unlink()

from app.config import settings

settings.database_url = f"sqlite+aiosqlite:///{TMP_DB.as_posix()}"

from fastapi.testclient import TestClient
from app.web.server import app

OUT = ROOT / "_audit_work" / "2026-12-14" / "ui"
OUT.mkdir(parents=True, exist_ok=True)

client = TestClient(app)
for name, url in (("index", "/"), ("order", "/order")):
    r = client.get(url)
    print(name, r.status_code, len(r.text))
    (OUT / f"{name}.html").write_text(r.text, encoding="utf-8")

print("saved to", OUT)
