# Production readiness — Furniture Calculator

## Mission
Deliver a commercial pre-sales estimator from photo, dimensioned sketch or PDF design album to internal itemized estimate and three independent customer quotations (Standard, Premium, VIP). Not a CAD/CAM replacement. Telegram ingestion and notifications; web confirmation of geometry, assumptions and estimate.

## Execution rules
Compare branch with current commit-changes; inspect changes before applying old audit findings. Record baseline SHA, tests and runtime. Work in small commits, do not merge/deploy without owner approval. Do not claim passing tests without logs. Maintain PROGRESS.md with evidence, blockers and next actions. Never commit customer documents, supplier price lists, credentials or private dataset paths. Use synthetic fixtures in git.

## P0: security and correctness
Audit authentication, authorization, project ownership/IDOR, path traversal, upload limits/types, Docker build context, secret exposure, dependency security, migrations and backup/restore. Escalate credential rotation and repository visibility decisions to owner. Fail closed. Verify previous findings against HEAD rather than assuming they persist.
Trace every path from input to Telegram, web, Excel and PDF. One canonical immutable priced estimate / CostBreakdown, with Decimal arithmetic and price snapshot. Each item must have SKU, category, purchase and calculation units, quantity, unit price, total, source and reason. Missing mandatory price or quantity blocks final approval; zero allowed only for explicitly included/free items with reason. Test duplicates, stale prices, discounts, rounding and equality of line totals to final quote. Test approval bypasses and loss of module fields on recalculation.
Implement versioned financial settings. Confirm owner policy: 30% markup on agreed calculation base; customer delivery 10000 RUB once per order; actual delivery cost tracked separately. Tax/payment model must be explicitly approved; do not silently substitute historical coefficients or assume base for markup. Separate cost, markup, tax, fees and rounding. Preserve historical mode for regression, not production defaults.

## P0: reference dataset
Inventory all authorized project folders, recursively; hash/deduplicate revisions; identify input image/album, Excel workbook, quote, production drawings and actual consumption separately. Extract cell formulas, cached values, units, quantities, prices, sheet names and formula ranges. Detect missing totals, duplicate alternatives, mislabeled options, external links and uncached formulas. Cross-check Excel against quote scope, date, delivery, countertop and payment method. Historical Excel is manager estimate, not verified production truth. Never silently fill missing facts. Produce private manifest and anonymized summary. Group all variants and revisions of same project into one split; hold out independent projects before tuning. At least 10–20 initial complete cases if available; report exact counts, exclusions and evidence. Use actual production records when available; distinguish price agreement with manager estimate from true cost accuracy.

## P1: recognition and reconstruction
Inspect existing image_analyzer, scale_calc, quantity_calc, hardware_calc, sheet_calc, price_manager, calculation_service and web server (resolve actual paths). Preserve useful existing Guillotine and edge calculation if verified. PDF ingestion: extract vector text and dimensions, rasterize relevant pages, handle multipage albums, deduplicate views of same furniture. Global scene identification followed by high resolution crop analysis, geometry cross-check across elevations/plans and explicit uncertainty. Do not merge adjacent identical doors into one carcass by default. Separate observed facts, inferred values and manager-confirmed overrides. A photo without scale requires control dimension or clearly labeled provisional estimate; do not promise 5% accuracy on unknowable geometry.
Define versioned typed schema: project/room/item/module/part, width height depth in mm, source and confidence for each field, material/decor, grain, edge sides, drawer count, hinge type, shelves, glass, panels, hardware and options. Validate dimensions and preserve fields across all interfaces. Human corrections invalidate stale estimates but survive subsequent recomputation.
Parametric templates: base/wall/tall kitchen, corners, sink and appliance housing, drawers, wardrobe, dressing room, vanity, console, shelves, display cabinet, desk, panels. Include backs, partitions, visible end panels using facade material, structural support, clearances. Mark unusual curved/milled pieces for specialist review.

## P1: material and hardware calculation
Compute parts and edge lengths from geometry. Compare area +30%, area +20%, parametric +10%, and existing/alternative 2D nesting with actual sheet sizes, kerf, trim, grain, rotation and decor restrictions. Compare material consumption and runtime on identical projects; distinguish estimate reserve from packing waste, never double count. Pool compatible parts across order; track reusable remnants only if available and approved. Do not use blanket sheet sizes or utilization factors as truth.
Hardware: select hinge count and model using verified manufacturer load/dimension tables, facade weight and mounting conditions; drawer series by internal dimensions, load and compatibility. Handle mixed brands per module. Calculate GOLA, handles, supports, mounting, rods, baskets, lift mechanisms, glass profiles, connectors, lighting (strip, profile, diffuser, PSU, sensor and accessories). Verify relevant current standards and manufacturer specifications; cite versions in rules, do not invent tables. Countertop separate calculation/quote, dimensions, cutouts, edges, joins, backsplash, sinks, remnants and explicit inclusion/exclusion.

## P1: price catalogue and proposals
Import supplier prices with SKU, series, material thickness, sheet dimensions, grain, purchase unit, calculation unit, supplier discount, effective date and version. Validate conversions; no silent fuzzy SKU matches for mandatory items. Snapshot prices for each estimate. Standard/Premium/VIP share confirmed geometry, independently select compatible materials/hardware and reprice; no flat price multiplier. Explicitly disclose any design changes. PDF and XLSX generated from same approved estimate ID and version. Distinguish options and alternatives from additive lines. Separate internal cost from customer-facing quote. 

## P1: user workflow
Telegram upload -> project job -> web review with image/geometry/assumptions -> three estimates -> explicit manager approval -> PDF/XLSX. Idempotent retry, access control, job state, timeout and error handling. Any unresolved mandatory field or price prevents final quote; provisional estimate clearly labeled. Persist corrections and audit trail.

## Acceptance and release
Baseline and regression tests; unit tests for parts, grain, edges, hardware, price units, Decimal and financial rules; integration for upload/approval/exports; security tests; real end-to-end recognition on held-out projects, not mocked VLM results. Report absolute percentage error per case and mean (target <=5%, max <=10% on accepted eligible cases), separate material/hardware and price error, coverage/abstention, manager intervention, end-to-end latency target <=120s for typical projects (report median/p95 and input size; no unsupported guarantee). Reconcile all mandatory components and final totals exactly. Do not exclude failures without reporting them. Require owner/technologist approval of unresolved financial and production rules. Pilot in shadow mode before customer use. Deliver PR, reproducible test commands/logs, benchmark report, configuration and deployment/rollback instructions.

## Order of work
1. Baseline, security and correctness fixes.
2. Private dataset inventory and validated reference cases.
3. Canonical estimate + financial policy + catalogue.
4. Image/PDF recognition and typed module model.
5. Parts, nesting, hardware, countertop and LED.
6. Independent variants, web approval, exports.
7. Benchmark, fixes, pilot and release candidate.
At each stage: code, tests, commit, evidence. Continue unblocked tasks when owner input is required. No fabricated results.
