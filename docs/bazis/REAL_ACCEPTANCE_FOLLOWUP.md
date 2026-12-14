# Follow-up after failed real CAD acceptance (2026-12-14)

The previous 650 mm candidate is rejected. Do not repair it in place.
Start from the untouched 600 mm source and retain its original hash.

## 600 mm purchase evidence first

Use the real tree export and tree_to_spec to save a local BAZIS_SPEC.json
if the earlier diagnostic run did not produce it. Keep the tree bound to
its source B3D hash. Run:

    python scripts/bazis_mapping_review.py --spec <BAZIS_SPEC.json> --database <price_copy.db> --output <new_mapping_review.json>

The script opens the SQLite catalog read-only. Repeated CAD records are
grouped by material identity and dimensions; exact code and category
candidates are NOT approvals. Review existing catalog items and project
evidence first. Do not add or invent prices. Nominal edge sizes and CAD
hardware object counts are not verified purchase quantities. Write actual
confirmed mappings only through the established review workflow and only
with explicit evidence and authorization. Keep reports local.

## Width experiment (BAZ-02)

Run the updated gateway from this worktree, with the same isolated root
and no concurrent old gateway. Submit the normal tree operation on the
original 600 mm B3D. The export now includes per-object global bounds and
child count. Derive the plan from that fresh tree; do not use paths or
coordinates from the invalid 650 mm file.

New job operation: module_resize_plan.

Top-level fields: job_id, operation, path (source B3D), source_sha256,
save_to (new B3D under gateway/output), plan.

plan fields:
- schema_version: 1
- source_bounds_mm and target_bounds_mm: each has min and max, [x,y,z]
- entries: one explicit entry for each actual panel; add only justified
  rigid hardware group moves, without selecting ancestors and descendants together.

Each entry: path (model.0.etc from the fresh tree), source_name,
source_bounds_mm, target_bounds_mm, kind ('panel' or 'rigid').
Panel entries also carry source_size_mm and target_size_mm, [ContourWidth,
ContourHeight, Thickness]. Only positive width growth in global X is
supported. No change in Y/Z is allowed. A resized contour width must
align with X. Do not guess panel orientation or hardware movement.

The helper changes panels in place without AddCopy, checks the plan before
editing, verifies object bounds, panel dimensions/material/edge count,
hierarchy and measurable untouched/rigid descendants, saves a new file
and verifies after reload. It returns diagnostic_only=true and
production_verified=false. The initial geometric tolerance of 0.1 mm is
a test comparison tolerance, not a production tolerance. A candidate
saved before a reload failure must remain rejected.

Standalone mock test (Node 18+; not a BAZIS test):

    node docs/bazis/scripts/test_resize_width_plan.js

Actual 650 mm acceptance additionally requires independent inspection
of connections, fittings, drilling, grooves, texture and edge parameters,
and confirmation by a real technologist. Do not create a reviewed manifest
entry from the diagnostic result alone. If the operation is unsupported by
the actual BAZIS runtime, record the exact failure and leave the candidate
rejected.

The native XML export and the fast unavailable-gateway rejection remain
open. Do not merge the branches or change the working price DB.
