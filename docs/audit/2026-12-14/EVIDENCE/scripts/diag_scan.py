"""Диагностический сканер аудита 2026-12-14 (только чтение)."""
from __future__ import annotations

import ast
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(".").resolve()
APP = ROOT / "app"


def mod_name(p: Path, base: Path) -> str:
    rel = p.relative_to(base).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def imports_of(p: Path) -> list[str]:
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                out.append(node.module)
            elif node.module:
                out.append("." * node.level + node.module)
    return out


modules: dict[str, Path] = {}
for p in APP.rglob("*.py"):
    modules["app." + mod_name(p, APP)] = p

graph: dict[str, set[str]] = defaultdict(set)
edges: list[tuple[str, str, int]] = []
for name, p in modules.items():
    for imp in imports_of(p):
        parts = imp.split(".")
        if parts[0] != "app":
            continue
        target = None
        for i in range(len(parts), 0, -1):
            cand = ".".join(parts[:i])
            if cand in modules:
                target = cand
                break
        if target and target != name:
            graph[name].add(target)

# cycles (DFS)
WHITE, GRAY, BLACK = 0, 1, 2
color = defaultdict(int)
stack: list[str] = []
cycles: list[list[str]] = []


def dfs(u: str) -> None:
    color[u] = GRAY
    stack.append(u)
    for v in sorted(graph.get(u, ())):
        if color[v] == GRAY:
            i = stack.index(v)
            cycles.append(stack[i:] + [v])
        elif color[v] == WHITE:
            dfs(v)
    stack.pop()
    color[u] = BLACK


for m in sorted(modules):
    if color[m] == WHITE:
        dfs(m)

# reverse graph for unused
rev = defaultdict(set)
for u, vs in graph.items():
    for v in vs:
        rev[v].add(u)

unused = sorted(m for m in modules if not rev.get(m) and not m.startswith("app.") is False and m not in {"app.main", "app.bot.bot", "app.web.server"})

print("== modules:", len(modules))
print("== internal edges:", sum(len(v) for v in graph.values()))
print("== import cycles:", len(cycles))
for c in cycles[:20]:
    print("  CYCLE:", " -> ".join(c))

print("\n== modules with no internal importer (potential dead/entry):")
for m in sorted(modules):
    if not rev.get(m):
        print("  ", m)

print("\n== total app LOC:", sum(len(p.read_text(encoding='utf-8', errors='replace').splitlines()) for p in modules.values()))

# Pattern scan over app + scripts
patterns = {
    "sqlite3.connect": r"sqlite3\.connect",
    "CREATE TABLE": r"CREATE TABLE",
    "calculate_order(": r"calculate_order\(",
    "calculate_cost(": r"calculate_cost\(",
    "calculate_full_cost(": r"calculate_full_cost\(",
    "joint_nesting": r"joint_nesting",
    "technological_waste": r"technological_waste",
    "product_from_result": r"product_from_result",
    "material_cost_override": r"material_cost_override",
    "MODEL_COST": r"MODEL_COST",
    "subprocess": r"subprocess\.",
    "hardcoded_C_paths": r"[A-Za-z]:\\\\|[A-Za-z]:/",
    "TODO/FIXME/HACK": r"TODO|FIXME|HACK|XXX",
    "except pass": r"except[^:]*:\s*(pass|\.\.\.)",
}
print("\n== pattern hits (app, scripts) ==")
for label, pat in patterns.items():
    rx = re.compile(pat)
    hits = []
    for base in (APP, ROOT / "scripts"):
        for p in base.rglob("*.py"):
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                if rx.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:140]}")
    print(f"\n-- {label}: {len(hits)}")
    for h in hits[:40]:
        print("  ", h)

# Route inventory for web
web = ROOT / "app" / "web" / "server.py"
text = web.read_text(encoding="utf-8", errors="replace")
print("\n== web routes ==")
for i, line in enumerate(text.splitlines(), 1):
    if re.search(r"@app\.(get|post|put|delete|patch)|@router\.", line):
        print(f"  {i}: {line.strip()}")
