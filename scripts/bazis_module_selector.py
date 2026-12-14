"""Select reviewed BAZIS modules; inventory names are discovery hints only."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
from pathlib import Path, PureWindowsPath

AXES = ("width", "height", "depth")
TOLERANCE_MM = 1.0
PREFIX = {"lower_base": "шн", "drawer_base": "шн", "upper_base": "шв",
          "tall": "шп", "corner": "шв"}
NAME = re.compile(r"^(шн|шв|шп)(\d+)[хx×](\d+)[хx×](\d+)(?:-|$)", re.I)


class SelectionError(ValueError):
    def __init__(self, code: str, candidates: list[dict] | None = None):
        super().__init__(code)
        self.code = code
        self.candidates = candidates or []


def kind(value: str) -> str:
    return "tall" if value == "penal" else value


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str):
        raise ValueError("invalid module path")
    p = PureWindowsPath(relative)
    if (p.drive or p.root or not p.parts or ".." in p.parts
            or p.suffix.lower() != ".b3d"
            or any(any(c in part for c in '\"<>|?*:') for part in p.parts)):
        raise ValueError("invalid module path")
    root = root.resolve()
    resolved = root.joinpath(*p.parts).resolve()
    if root not in resolved.parents:
        raise ValueError("module outside library")
    return resolved


def discover(index: Path, module_type: str, target: dict, limit: int = 8) -> list[dict]:
    """Rank nominal filename dimensions; never return an approved selection."""
    prefix = PREFIX.get(kind(module_type))
    if not prefix or not index.is_file():
        return []
    rows = []
    with index.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            name = row.get("name", "")
            match = NAME.match(name)
            if not match or match[1].casefold() != prefix:
                continue
            relative = row.get("path", "")
            try:
                safe_path(index.parent, relative)
            except ValueError:
                continue
            # Index includes appliance fragments and autosaves. Do not select them.
            if "кухни модули" not in relative.casefold():
                continue
            lower = name.casefold()
            if kind(module_type) == "drawer_base" and "ящ" not in lower:
                continue
            if kind(module_type) == "corner" and "-уг-" not in lower:
                continue
            if kind(module_type) == "upper_base" and "-уг-" in lower:
                continue
            height, depth, width = map(int, match.groups()[1:])
            nominal = dict(zip(AXES, (width, height, depth)))
            distance = sum(abs(nominal[axis] - target[axis]) for axis in AXES)
            rows.append((distance, relative, {"name": name, "path": relative,
                         "nominal_mm": nominal, "status": "unverified_candidate"}))
    rows.sort(key=lambda row: (row[0], row[1].casefold(), row[1]))
    return [row[2] for row in rows[:limit]]


def _dimensions_match(actual: object, target: dict) -> bool:
    return isinstance(actual, dict) and all(
        type(actual.get(axis)) in (int, float) and math.isfinite(actual[axis])
        and actual[axis] > 0 and abs(actual[axis] - target[axis]) <= TOLERANCE_MM
        for axis in AXES
    )


def select_module(module: dict, target: dict, *, index: Path, manifest: Path,
                  roots: dict[str, Path], staging: Path) -> dict:
    """Use only explicitly reviewed construction, dimensions and file revision."""
    module_type = kind(module.get("type", ""))
    if module_type not in PREFIX:
        raise SelectionError("unsupported_or_missing_module")
    def reject(code: str):
        raise SelectionError(code, discover(index, module_type, target))

    construction = module.get("construction_id")
    if not isinstance(construction, str) or not construction.strip():
        reject("construction_not_confirmed")
    features = {key: module.get(key) for key in ("facades", "drawers")}
    if any(type(value) is not int or value < 0 for value in features.values()):
        reject("construction_features_not_confirmed")
    # Optional confirmed requirements must also match; construction_id captures
    # the explicit configuration (e.g. sink, appliance opening, hinge side).
    for key in ("appliance", "hinge_side", "shelves", "handle_system", "back_type"):
        if key in module:
            features[key] = module[key]
    if not manifest.is_file():
        reject("no_reviewed_library")
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("modules"), list):
        raise SelectionError("invalid_reviewed_library")
    preferred = module.get("bazis_module_id")
    matches = []
    seen_ids = set()
    for row in data["modules"]:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not row["id"].strip() or row["id"] in seen_ids):
            raise SelectionError("invalid_reviewed_library")
        seen_ids.add(row["id"])
        if (row.get("status") != "reviewed" or kind(row.get("type", "")) != module_type
                or row.get("construction_id") != construction
                or not _dimensions_match(row.get("measured_mm"), target)
                or (preferred is not None and row.get("id") != preferred)):
            continue
        actual = row.get("features")
        if not isinstance(actual, dict) or any(key not in actual or type(actual[key]) is not type(value)
                                               or actual[key] != value for key, value in features.items()):
            continue
        matches.append(row)
    if not matches:
        reject("no_exact_reviewed_module")
    if len(matches) != 1:
        reject("ambiguous_reviewed_module")
    row = matches[0]
    if not all(isinstance(row.get(key), str) and row[key].strip()
               for key in ("id", "reviewed_by", "evidence", "sha256")):
        raise SelectionError("invalid_reviewed_module")
    try:
        source = safe_path(roots[row["root"]], row["path"])
    except (ValueError, KeyError, TypeError) as exc:
        raise SelectionError("invalid_reviewed_module_path") from exc
    if not source.is_file() or not source.stat().st_size or digest(source) != row["sha256"].lower():
        raise SelectionError("reviewed_module_revision_mismatch")
    staging.parent.mkdir(parents=True, exist_ok=True)
    if staging.exists():
        raise SelectionError("staging_already_exists")
    # The gateway receives a job-specific copy, never a mutable library source.
    with source.open("rb") as src, staging.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    if digest(staging) != row["sha256"].lower():
        raise SelectionError("staged_module_revision_mismatch")
    return {"id": row["id"], "path": str(staging.resolve()), "sha256": row["sha256"].lower(),
            "construction_id": construction, "evidence": row["evidence"]}
