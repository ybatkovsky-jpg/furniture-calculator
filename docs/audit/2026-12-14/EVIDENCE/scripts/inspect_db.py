import sqlite3
from pathlib import Path

c = sqlite3.connect("data/furniture.db")
tables = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("TABLES:", tables)
for t in tables:
    n = c.execute(f"select count(*) from {t}").fetchone()[0]
    print(f"  {t}: {n}")
print("integrity:", c.execute("pragma integrity_check").fetchone())
print("journal:", c.execute("pragma journal_mode").fetchone())
print("fk:", c.execute("pragma foreign_keys").fetchone())

for name in ("orders", "order_versions", "order_approvals"):
    if name in tables:
        print(name, "cols:", [r[1] for r in c.execute(f"pragma table_info({name})")])
