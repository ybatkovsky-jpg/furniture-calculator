/* Diagnostic width/depth edit for arbitrary construction types. BAZIS Script API;
   no automatic production approval.

   schema_version 2:
   - axis 0 = X (width), 1 = Y (height), 2 = Z (depth);
   - delta may be positive (grow) or negative (shrink);
   - per-panel growth and per-object shift;
   - panel contour side is derived from the measured span on the axis;
   - coplanar panels must not gain overlap and small gaps (< 20 mm) must stay;
   - the "Габаритная рамка" (drawing frame) is auxiliary: it is not part of
     the product bounds and may stay in place on shrink;
   - leaf inventory (names + counts) is compared before/after, so the number
     of fittings cannot change even if an object happens to be recreated.

   schema_version 1 is still readable (axis = X, non-negative growth).
*/
function applyResizeWidthPlan(plan, savePath) {
    var tol = 0.1;
    var gapTol = 0.5;
    // Заводские системы ящиков нельзя растягивать как панель ЛДСП: при
    // изменении ширины они подбираются заново по номинальному размеру.
    var FACTORY_SYSTEM = /(\u043a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430)|(\u043d\u0430\u043f\u0440\u0430\u0432\u043b\u044f\u044e\u0449)|legrabox|tandembox|metabox|avantech|innotech|start\s*push/i;
    function fail(msg) { throw new Error(msg); }
    function finite(v) { return typeof v === 'number' && isFinite(v); }
    function isFactory(node) {
        try { return FACTORY_SYSTEM.test(String(node.Name)); } catch (e) { return false; }
    }
    function factoryAncestor(node) {
        var current = node;
        for (var depth = 0; depth < 40 && current; depth++) {
            if (isFactory(current)) return true;
            try { current = current.Owner; } catch (e) { current = null; }
        }
        return false;
    }
    function vector(v) {
        if (!Array.isArray(v) || v.length !== 3 || !v.every(finite)) fail('invalid vector');
        return v;
    }
    function box(v) {
        if (!v) fail('missing bounds');
        vector(v.min); vector(v.max);
        for (var k = 0; k < 3; k++) if (v.max[k] < v.min[k]) fail('inverted bounds');
        return v;
    }
    function xyz(v) { return vector([v.x, v.y, v.z]); }
    function bounds(o) { return box({min: xyz(o.GabMin), max: xyz(o.GabMax)}); }
    function same(a, b) { return Math.abs(a - b) <= tol; }
    function equalVec(a, b) { return a.every(function(v, i) { return same(v, b[i]); }); }
    function equalBox(a, b) { return equalVec(a.min, b.min) && equalVec(a.max, b.max); }
    function span(b, i) { return b.max[i] - b.min[i]; }
    function size(o) { return vector([o.ContourWidth, o.ContourHeight, o.Thickness]); }
    function overlap(aMin, aMax, bMin, bMax) {
        return Math.min(aMax, bMax) - Math.max(aMin, bMin);
    }
    function isAux(node) {
        try {
            var n = String(node.Name);
            return n.indexOf('\u0413\u0430\u0431\u0430\u0440\u0438\u0442\u043d\u0430\u044f \u0440\u0430\u043c\u043a\u0430') >= 0 ||
                   n.indexOf('\u041b\u0438\u043d\u0438\u044f \u0441\u0442\u044b\u043a\u0430') >= 0;
        } catch (e) { return false; }
    }
    function lookup(path) {
        if (typeof path !== 'string' || !/^model(?:\.(?:0|[1-9][0-9]*))+$/.test(path)) fail('invalid object path');
        var ids = path.split('.'), o = Model;
        for (var j = 1; j < ids.length; j++) {
            var i = Number(ids[j]);
            if (!(i < o.Count)) fail('object path missing: ' + path);
            o = o.Objects[i];
        }
        return o;
    }
    function modelBounds() {
        var b = null;
        function visit(o) {
            if (isAux(o)) return;
            var n = 0; try { n = o.Count || 0; } catch (e) {}
            if (n > 0) {
                for (var i = 0; i < n; i++) visit(o.Objects[i]);
                return;
            }
            var measured = null;
            try { measured = bounds(o); } catch (e) {}
            if (measured) {
                if (!b) b = {min: measured.min.slice(), max: measured.max.slice()};
                else for (var k = 0; k < 3; k++) {
                    b.min[k] = Math.min(b.min[k], measured.min[k]);
                    b.max[k] = Math.max(b.max[k], measured.max[k]);
                }
            }
        }
        for (var i = 0; i < Model.Count; i++) visit(Model.Objects[i]);
        if (!b) fail('model has no measurable product objects');
        return box(b);
    }
    function isPanelObject(o) {
        try { return finite(o.Thickness) && o.Thickness > 0 && o.Thickness <= 60; } catch (e) { return false; }
    }
    function snapshot() {
        var rows = {};
        function walk(o, path) {
            var measured = null;
            try { measured = bounds(o); } catch (e) {}
            rows[path] = {name: String(o.Name), count: o.Count || 0, bounds: measured,
                          aux: isAux(o)};
            for (var i = 0; i < rows[path].count; i++) walk(o.Objects[i], path + '.' + i);
        }
        for (var i = 0; i < Model.Count; i++) walk(Model.Objects[i], 'model.' + i);
        return rows;
    }
    function leafInventory() {
        var counts = {};
        function walk(o, path, panelAncestor) {
            var name = String(o.Name);
            var kids = 0; try { kids = o.Count || 0; } catch (e) {}
            var isPanel = isPanelObject(o);
            if (kids === 0 && !panelAncestor && !isPanel && !isAux(o)) {
                var key = name;
                counts[key] = (counts[key] || 0) + 1;
            }
            for (var i = 0; i < kids; i++) walk(o.Objects[i], path + '.' + i, panelAncestor || isPanel);
        }
        for (var i = 0; i < Model.Count; i++) walk(Model.Objects[i], 'model.' + i, false);
        return counts;
    }
    function equalInventory(a, b) {
        var ka = Object.keys(a), kb = Object.keys(b);
        if (ka.length !== kb.length) return false;
        for (var i = 0; i < ka.length; i++) {
            if (a[ka[i]] !== b[ka[i]]) return false;
        }
        return true;
    }
    function material(o) { return String(o.MaterialName); }
    function edgeCount(o) { try { return o.Butts.Count; } catch (e) { return null; } }
    if (plan && plan.auto) plan = buildAutoResizePlan(plan.axis, plan.delta);
    if (!plan || (plan.schema_version !== 1 && plan.schema_version !== 2) ||
            !Array.isArray(plan.entries) || !plan.entries.length) fail('invalid resize plan');
    plan.entries.forEach(function(entry) {
        if (entry.kind === 'panel' && factoryAncestor(lookup(entry.path))) {
            fail('factory drawer system must be reselected, not stretched: ' + entry.path);
        }
    });
    var axis = plan.schema_version === 2 ? Number(plan.axis) : 0;
    if (axis !== 0 && axis !== 1 && axis !== 2) fail('only X, Y or Z axis supported');
    var others = [0, 1, 2].filter(function(a) { return a !== axis; });
    var before = box(plan.source_bounds_mm), target = box(plan.target_bounds_mm);
    var delta = span(target, axis) - span(before, axis);
    if (!finite(delta) || Math.abs(delta) <= tol) fail('zero width change');
    for (var k = 0; k < 3; k++) {
        if (k === axis) continue;
        if (!same(before.min[k], target.min[k]) || !same(before.max[k], target.max[k])) {
            fail('only one axis may change: other axes must not change');
        }
    }
    if (!equalBox(modelBounds(), before)) fail('source model bounds mismatch');
    var originalInventory = leafInventory();
    var states = [], paths = [], expectedPanels = 0, actualPanels = 0;
    Model.forEachPanel(function(p) { actualPanels++; });
    // Validate every target before editing anything; no parent/child double move.
    plan.entries.forEach(function(entry) {
        var o = lookup(entry.path), src = box(entry.source_bounds_mm), dst = box(entry.target_bounds_mm);
        if (String(o.Name) !== entry.source_name || !equalBox(bounds(o), src)) fail('source identity/bounds mismatch: ' + entry.path);
        paths.forEach(function(p) {
            if (p === entry.path || p.indexOf(entry.path + '.') === 0 || entry.path.indexOf(p + '.') === 0) fail('overlapping object paths');
        });
        paths.push(entry.path);
        var dx = dst.min[axis] - src.min[axis];
        var grow = span(dst, axis) - span(src, axis);
        if (!finite(dx) || !finite(grow)) fail('non-finite transformation: ' + entry.path);
        if (delta > 0) {
            if (dx < -tol || grow < -tol || dx > delta + tol || grow > delta + tol || dx + grow > delta + tol) {
                fail('transformation outside delta: ' + entry.path);
            }
        } else {
            if (dx > tol || grow > tol || dx < delta - tol || grow < delta - tol || dx + grow < delta - tol) {
                fail('transformation outside delta: ' + entry.path);
            }
        }
        for (var k = 0; k < 3; k++) {
            if (k === axis) continue;
            if (!same(src.min[k], dst.min[k]) || !same(src.max[k], dst.max[k])) {
                fail('non-width transformation (other axis): ' + entry.path);
            }
        }
        var state = {entry: entry, object: o, material: null, edges: null, growDimension: null};
        if (entry.kind === 'panel') {
            expectedPanels++;
            var s = vector(entry.source_size_mm), t = vector(entry.target_size_mm);
            if (!equalVec(size(o), s) || s.some(function(v) { return v <= 0; }) || t.some(function(v) { return v <= 0; }) ||
                    !same(s[2], t[2])) fail('invalid panel dimensions: ' + entry.path);
            if (same(grow, 0)) {
                if (!equalVec(s, t)) fail('move-only panel cannot change size: ' + entry.path);
            } else {
                var wAligned = same(span(src, axis), s[0]);
                var hAligned = same(span(src, axis), s[1]);
                if (!wAligned && !hAligned) fail('panel contour not aligned with growth axis: ' + entry.path);
                // Квадратная панель (столешница 600×600): план может явно
                // указать, какая сторона контура лежит вдоль оси.
                if (entry.dimension === 'width' && !wAligned) fail('declared width dimension not aligned: ' + entry.path);
                if (entry.dimension === 'height' && !hAligned) fail('declared height dimension not aligned: ' + entry.path);
                // Square panel (например, столешница 600×600): шириной считаем
                // ContourWidth. Если локальная ось на самом деле другая, verify
                // поймает расхождение bounds до сохранения.
                if (entry.dimension === 'height' || (!entry.dimension && !wAligned)) {
                    if (!same(t[1], s[1] + grow) || !same(t[0], s[0])) fail('panel height growth mismatch: ' + entry.path);
                    state.growDimension = 'height';
                } else {
                    if (!same(t[0], s[0] + grow) || !same(t[1], s[1])) fail('panel width growth mismatch: ' + entry.path);
                    state.growDimension = 'width';
                }
            }
            state.material = material(o); state.edges = edgeCount(o);
        } else if (entry.kind === 'rigid') {
            if (!same(span(src, axis), span(dst, axis))) fail('rigid group cannot resize');
            function containsSheet(node) {
                try { if (isPanelObject(node)) return true; } catch (e) {}
                for (var j = 0; j < (node.Count || 0); j++) if (containsSheet(node.Objects[j])) return true;
                return false;
            }
            if (containsSheet(o)) fail('rigid path contains sheet panel: ' + entry.path);
        } else fail('unknown entry kind');
        states.push(state);
    });
    if (expectedPanels !== actualPanels) fail('not every panel is explicitly listed');

    // Panels: no new overlap and no changed small gap (doors) along the axis.
    var panels = states.filter(function(s) { return s.entry.kind === 'panel'; });
    for (var i = 0; i < panels.length; i++) {
        for (var j = i + 1; j < panels.length; j++) {
            var a = panels[i].entry, b = panels[j].entry;
            // Только компланарные панели (одна и та же плоскость на обоих
            // остальных осях): иначе боковина и дверь «пересекаются» в узле.
            var sameRow = true;
            for (var q = 0; q < others.length; q++) {
                var kk = others[q];
                if (!same(a.source_bounds_mm.min[kk], b.source_bounds_mm.min[kk]) ||
                        !same(a.source_bounds_mm.max[kk], b.source_bounds_mm.max[kk])) {
                    sameRow = false;
                    break;
                }
            }
            if (!sameRow) continue;
            var beforeAxis = overlap(a.source_bounds_mm.min[axis], a.source_bounds_mm.max[axis],
                                     b.source_bounds_mm.min[axis], b.source_bounds_mm.max[axis]);
            var afterAxis = overlap(a.target_bounds_mm.min[axis], a.target_bounds_mm.max[axis],
                                    b.target_bounds_mm.min[axis], b.target_bounds_mm.max[axis]);
            if (afterAxis > Math.max(0, beforeAxis) + gapTol) {
                fail('new panel overlap: ' + a.path + ' / ' + b.path);
            }
            if (beforeAxis < -gapTol && -beforeAxis < 20) {
                if (Math.abs((-afterAxis) - (-beforeAxis)) > gapTol) {
                    fail('panel gap changed: ' + a.path + ' / ' + b.path);
                }
            }
        }
    }

    var original = snapshot();
    states.forEach(function(state) {
        var entry = state.entry, o = state.object;
        if (entry.kind === 'panel' &&
                (!same(entry.source_size_mm[0], entry.target_size_mm[0]) ||
                 !same(entry.source_size_mm[1], entry.target_size_mm[1]))) {
            var local = o.GMin;
            o.Contour.Fit(local.x, local.y, local.x + entry.target_size_mm[0], local.y + entry.target_size_mm[1]);
            o.Build();
        }
        var now = bounds(o), dst = entry.target_bounds_mm;
        var move = dst.min.map(function(v, i) { return v - now.min[i]; });
        if (move.some(function(v) { return Math.abs(v) > tol; })) o.TranslateGCS(NewVector(move[0], move[1], move[2]));
    });
    function verify(stage) {
        var rows = [], panelsCount = 0;
        Model.forEachPanel(function(p) { panelsCount++; });
        if (panelsCount !== actualPanels || !equalBox(modelBounds(), target)) {
            var mb = null;
            try { mb = modelBounds(); } catch (e) { mb = String(e); }
            var badOut = [], curSnap = snapshot();
            Object.keys(curSnap).forEach(function(p) {
                var row = curSnap[p];
                if (!row.bounds || row.aux || row.count !== 0) return;
                if (row.bounds.min[axis] < target.min[axis] - 0.2 ||
                        row.bounds.max[axis] > target.max[axis] + 0.2) {
                    badOut.push(p + ': ' + row.name);
                }
            });
            fail(stage + ': model bounds/count mismatch ' + JSON.stringify({
                actual: mb, target: target, panels: panelsCount, expectedPanels: actualPanels,
                listedPanels: expectedPanels, outside: badOut.slice(0, 6)
            }));
        }
        if (!equalInventory(originalInventory, leafInventory())) fail(stage + ': leaf inventory changed');
        states.forEach(function(state) {
            var entry = state.entry, o = lookup(entry.path), b = bounds(o);
            if (String(o.Name) !== entry.source_name || !equalBox(b, entry.target_bounds_mm)) fail(stage + ': object bounds mismatch: ' + entry.path);
            if (entry.kind === 'panel' && (!equalVec(size(o), entry.target_size_mm) || material(o) !== state.material || edgeCount(o) !== state.edges)) fail(stage + ': panel size/material/edges mismatch: ' + entry.path);
            rows.push({path: entry.path, kind: entry.kind, bounds_mm: b});
        });
        var current = snapshot(), keys = Object.keys(original), unmeasured = 0;
        if (Object.keys(current).length !== keys.length) fail(stage + ': object count changed');
        keys.forEach(function(path) {
            var a = original[path], b = current[path];
            if (!b || b.name !== a.name || b.count !== a.count) fail(stage + ': hierarchy changed: ' + path);
            if (!a.bounds || !b.bounds) { unmeasured++; return; }
            var related = null, ancestor = false;
            states.forEach(function(state) {
                var p = state.entry.path;
                if (p === path || path.indexOf(p + '.') === 0) related = state.entry;
                if (p.indexOf(path + '.') === 0) ancestor = true;
            });
            if (ancestor || (related && related.kind === 'panel')) return;
            var d = related ? related.target_bounds_mm.min[axis] - related.source_bounds_mm.min[axis] : 0;
            var shifted = {min: a.bounds.min.slice(), max: a.bounds.max.slice()};
            shifted.min[axis] += d; shifted.max[axis] += d;
            if (!equalBox(shifted, b.bounds)) fail(stage + ': unexpected object displacement: ' + path);
        });
        return {stage: stage, bounds_mm: modelBounds(), axis: axis, panel_count: panelsCount, object_count: keys.length,
                unmeasured_object_count: unmeasured, entries: rows};
    }
    var built = verify('before_save');
    SaveModel(savePath);
    LoadModel(savePath);
    var reloaded = verify('after_reload');
    return {diagnostic_only: true, production_verified: false, axis: axis, delta_mm: delta,
            before_save: built, after_reload: reloaded};
}

/* Automatic plan from the loaded Model. Same rules as the Python client:
   full-width panels grow, coplanar panels with small gaps share the delta,
   far-side panels move, small far-zone objects move, other objects stay.
   Hardware is only translated; leaf inventory is checked by the helper. */
function buildAutoResizePlan(axis, delta) {
    var tol = 0.1;
    if (axis !== 0 && axis !== 1 && axis !== 2) throw new Error('auto: unsupported axis');
    if (!delta || Math.abs(delta) <= tol) throw new Error('auto: zero delta');
    function aBounds(o) {
        return {min: [o.GabMin.x, o.GabMin.y, o.GabMin.z],
                max: [o.GabMax.x, o.GabMax.y, o.GabMax.z]};
    }
    function aIsAux(o) {
        try {
            var n = String(o.Name);
            return n.indexOf('\u0413\u0430\u0431\u0430\u0440\u0438\u0442\u043d\u0430\u044f \u0440\u0430\u043c\u043a\u0430') >= 0 ||
                   n.indexOf('\u041b\u0438\u043d\u0438\u044f \u0441\u0442\u044b\u043a\u0430') >= 0;
        } catch (e) { return false; }
    }
    function aIsFactory(o) {
        try {
            return /(\u043a\u043e\u0440\u043e\u0431 \u044f\u0449\u0438\u043a\u0430)|(\u043d\u0430\u043f\u0440\u0430\u0432\u043b\u044f\u044e\u0449)|legrabox|tandembox|metabox|avantech|innotech|start\s*push/i
                .test(String(o.Name));
        } catch (e) { return false; }
    }
    function aSpan(b, i) { return b.max[i] - b.min[i]; }
    function aSame(a, b) { return Math.abs(a - b) <= 0.1; }
    function aModelBounds() {
        var b = null;
        function visit(o) {
            if (aIsAux(o)) return;
            var n = 0; try { n = o.Count || 0; } catch (e) {}
            if (n > 0) {
                for (var i = 0; i < n; i++) visit(o.Objects[i]);
                return;
            }
            var m = null;
            try { m = aBounds(o); } catch (e) {}
            if (!m) return;
            if (!b) b = {min: m.min.slice(), max: m.max.slice()};
            else for (var k = 0; k < 3; k++) {
                b.min[k] = Math.min(b.min[k], m.min[k]);
                b.max[k] = Math.max(b.max[k], m.max[k]);
            }
        }
        for (var i = 0; i < Model.Count; i++) visit(Model.Objects[i]);
        if (!b) throw new Error('auto: no measurable model');
        return b;
    }
    var before = aModelBounds();
    var spanW = aSpan(before, axis);
    var rows = [];
    function collect(o, path, factoryParent) {
        var b = null;
        try { b = aBounds(o); } catch (e) {}
        var n = 0; try { n = o.Count || 0; } catch (e) {}
        var factory = Boolean(factoryParent) || aIsFactory(o);
        if (b) {
            rows.push({
                path: path, object: o, name: String(o.Name), bounds: b, count: n,
                thickness: (typeof o.Thickness === 'number' ? o.Thickness : null),
                w: (typeof o.ContourWidth === 'number' ? o.ContourWidth : null),
                h: (typeof o.ContourHeight === 'number' ? o.ContourHeight : null),
                aux: aIsAux(o), factory: factory
            });
        }
        for (var i = 0; i < n; i++) collect(o.Objects[i], path + '.' + i, factory);
    }
    for (var i = 0; i < Model.Count; i++) collect(Model.Objects[i], 'model.' + i);
    var panels = rows.filter(function(r) {
        return r.thickness !== null && r.thickness > 0 && !r.aux && !r.factory &&
            r.w !== null && r.h !== null;
    });
    // Готовая система ящиков остаётся неизменной по размеру; изменить ширину
    // модуля можно только заменой системы на стандартный размер, а не
    // растяжением её панелей. Поэтому автоматический план отказывает.
    var factorySystems = rows.filter(function(r) {
        return r.factory && r.thickness !== null && r.thickness > 0;
    });
    if (factorySystems.length) {
        throw new Error('auto: factory drawer system must be reselected, not stretched: ' +
                        factorySystems.slice(0, 3).map(function(r) {
                            return r.name + ' [' + r.path + ']';
                        }).join('; '));
    }
    function spans(r) {
        return [r.bounds.max[0] - r.bounds.min[0], r.bounds.max[1] - r.bounds.min[1],
                r.bounds.max[2] - r.bounds.min[2]];
    }
    function normalAxis(r) {
        var sp = spans(r), best = -1, bestd = 1e9;
        for (var k = 0; k < 3; k++) {
            var d = Math.abs(sp[k] - r.thickness);
            if (d <= 0.5 && d < bestd) { best = k; bestd = d; }
        }
        return best;
    }
    var votes = {};
    panels.forEach(function(r) {
        var sp = spans(r), normal = normalAxis(r);
        if (normal < 0) return;
        var others = [0, 1, 2].filter(function(k) { return k !== normal; });
        var wUnique = others.filter(function(k) { return aSame(sp[k], r.w) && !aSame(sp[k], r.h); });
        var hUnique = others.filter(function(k) { return aSame(sp[k], r.h) && !aSame(sp[k], r.w); });
        if (wUnique.length === 1 && hUnique.length === 1 && wUnique[0] !== hUnique[0]) {
            votes[normal] = votes[normal] || {};
            votes[normal][wUnique[0]] = (votes[normal][wUnique[0]] || 0) + 1;
        }
    });
    function convention(normal) {
        var others = [0, 1, 2].filter(function(k) { return k !== normal; });
        var v = votes[normal] || {}, best = others[0], bestCount = -1;
        others.forEach(function(k) {
            var c = v[k] || 0;
            if (c > bestCount) { best = k; bestCount = c; }
        });
        return {w: best, h: others.filter(function(k) { return k !== best; })[0]};
    }
    panels.forEach(function(r) {
        var sp = spans(r), normal = normalAxis(r);
        var wAxis = -1, hAxis = -1;
        if (normal >= 0) {
            var others = [0, 1, 2].filter(function(k) { return k !== normal; });
            var wUnique = others.filter(function(k) { return aSame(sp[k], r.w) && !aSame(sp[k], r.h); });
            var hUnique = others.filter(function(k) { return aSame(sp[k], r.h) && !aSame(sp[k], r.w); });
            if (wUnique.length === 1 && hUnique.length === 1 && wUnique[0] !== hUnique[0]) {
                wAxis = wUnique[0]; hAxis = hUnique[0];
            } else {
                var conv = convention(normal);
                wAxis = conv.w; hAxis = conv.h;
            }
        }
        r.map = {normal: normal, wAxis: wAxis, hAxis: hAxis};
        r.parallel = normal !== axis && (wAxis === axis || hAxis === axis);
        r.dimension = r.parallel ? (wAxis === axis ? 'width' : 'height') : null;
    });
    // Coplanar panels with a small gap along the axis share the delta.
    var clusters = [];
    var grouped = {};
    panels.forEach(function(r) {
        if (!r.parallel || r.dimension === null) return;
        if (aSpan(r.bounds, axis) >= spanW - 8) return;
        // Мелкие декоративные панели (< 100 мм) не делят delta с дверями:
        // их рост/сдвиг решается отдельно, а не «пропорционально».
        if (aSpan(r.bounds, axis) < 100) return;
        var others = [0, 1, 2].filter(function(k) { return k !== axis; });
        var key = others.map(function(k) {
            return Math.round(r.bounds.min[k] * 2) / 2 + ':' + Math.round(r.bounds.max[k] * 2) / 2;
        }).join('|');
        (grouped[key] = grouped[key] || []).push(r);
    });
    Object.keys(grouped).forEach(function(key) {
        var list = grouped[key].slice().sort(function(a, b) { return a.bounds.min[axis] - b.bounds.min[axis]; });
        var current = [list[0]];
        for (var i = 1; i < list.length; i++) {
            var gap = list[i].bounds.min[axis] - current[current.length - 1].bounds.max[axis];
            if (gap >= -0.5 && gap < 20) current.push(list[i]);
            else { clusters.push(current); current = [list[i]]; }
        }
        clusters.push(current);
    });
    var growth = {}, shift = {};
    clusters.forEach(function(cluster) {
        if (cluster.length < 2) return;
        var step = delta / cluster.length;
        cluster.forEach(function(r, i) {
            growth[r.path] = step;
            shift[r.path] = step * i;
        });
    });
    panels.forEach(function(r) {
        if (growth[r.path] !== undefined) return;
        var sp = aSpan(r.bounds, axis);
        var minP = r.bounds.min[axis], maxP = r.bounds.max[axis];
        var center = (minP + maxP) / 2;
        var full = r.parallel && sp >= spanW - 8;
        var nearSide = minP <= before.min[axis] + 32 + tol;
        var farNear = maxP >= before.max[axis] - 40 - tol;
        var farZone = center >= before.max[axis] - 0.35 * spanW - tol;
        if (full) {
            growth[r.path] = delta; shift[r.path] = 0;
        } else if (r.parallel && sp >= 100) {
            if (nearSide) { growth[r.path] = delta; shift[r.path] = 0; }
            else if (farNear && sp < 0.5 * spanW) { shift[r.path] = delta; growth[r.path] = 0; }
            else if (sp >= Math.max(150, 0.25 * spanW)) { growth[r.path] = delta; shift[r.path] = 0; }
            else if (farZone) { shift[r.path] = delta; growth[r.path] = 0; }
            else { shift[r.path] = 0; growth[r.path] = 0; }
        } else if (farNear || farZone) {
            shift[r.path] = delta; growth[r.path] = 0;
        } else {
            shift[r.path] = 0; growth[r.path] = 0;
        }
    });
    var entries = [];
    var panelPaths = {};
    panels.forEach(function(r) {
        var g = growth[r.path] || 0, dx = shift[r.path] || 0;
        panelPaths[r.path] = true;
        var s = [r.w, r.h, r.thickness];
        var t = [r.w, r.h, r.thickness];
        if (g !== 0 && r.dimension === 'width') t[0] = r.w + g;
        if (g !== 0 && r.dimension === 'height') t[1] = r.h + g;
        var entry = {
            path: r.path, source_name: r.name, kind: 'panel',
            source_bounds_mm: {min: r.bounds.min.slice(), max: r.bounds.max.slice()},
            target_bounds_mm: {
                min: r.bounds.min.map(function(v, k) { return v + (k === axis ? dx : 0); }),
                max: r.bounds.max.map(function(v, k) { return v + (k === axis ? dx + g : 0); })
            },
            source_size_mm: s, target_size_mm: t
        };
        if (g !== 0 && r.dimension) entry.dimension = r.dimension;
        entries.push(entry);
    });
    function containsPoint(panel, point) {
        return point.every(function(v, k) {
            return panel.bounds.min[k] - 1 <= v && v <= panel.bounds.max[k] + 1;
        });
    }
    rows.forEach(function(r) {
        if (r.aux || r.thickness !== null && r.thickness > 0) return;
        if (r.count !== 0) return;
        var insidePanel = Object.keys(panelPaths).some(function(p) { return r.path.indexOf(p + '.') === 0; });
        if (insidePanel) return;
        var center = [0, 1, 2].map(function(k) { return (r.bounds.min[k] + r.bounds.max[k]) / 2; });
        var hosts = panels.filter(function(p) { return containsPoint(p, center); });
        var move = null;
        if (hosts.length) {
            var host = hosts[0];
            var hostSpan = Math.max(aSpan(host.bounds, axis), 0.001);
            var tt = (center[axis] - host.bounds.min[axis]) / hostSpan;
            tt = Math.min(1, Math.max(0, tt));
            var hostDx = shift[host.path] || 0;
            var hostGrow = growth[host.path] || 0;
            var leafMin = r.bounds.min[axis], leafMax = r.bounds.max[axis];
            var hostMin = host.bounds.min[axis], hostMax = host.bounds.max[axis];
            if (leafMin < hostMin - 1) {
                // Крепёж выступает за ближний край панели — он привязан к нему.
                move = hostDx;
            } else if (leafMax > hostMax + 1) {
                // Крепёж выступает за дальний край — движется вместе с ним.
                move = hostDx + hostGrow;
            } else {
                var proposed = hostDx + hostGrow * tt;
                var hostNewMin = hostMin + hostDx;
                var hostNewMax = hostMax + hostDx + hostGrow;
                var loShift = hostNewMin - leafMin;
                var hiShift = hostNewMax - leafMax;
                move = loShift <= hiShift
                    ? Math.min(hiShift, Math.max(loShift, proposed))
                    : proposed;
            }
        } else if (center[axis] >= before.max[axis] - 0.4 * spanW) {
            move = delta;
        }
        if (move !== null) {
            // Сдвиг крепежа не может выходить за пределы delta (иначе это уже
            // не изменение ширины, а перенос всего узла).
            if (delta > 0) move = Math.min(delta, Math.max(0, move));
            else move = Math.max(delta, Math.min(0, move));
        }
        if (move === null || Math.abs(move) < 0.5) return;
        entries.push({
            path: r.path, source_name: r.name, kind: 'rigid',
            source_bounds_mm: {min: r.bounds.min.slice(), max: r.bounds.max.slice()},
            target_bounds_mm: {
                min: r.bounds.min.map(function(v, k) { return v + (k === axis ? move : 0); }),
                max: r.bounds.max.map(function(v, k) { return v + (k === axis ? move : 0); })
            }
        });
    });
    var target = {min: before.min.slice(), max: before.max.slice()};
    target.max[axis] += delta;
    // Неподвижный или жёсткий объект (духовка, направляющие, короб) не должен
    // оказаться за новым габаритом: это повод отказаться, а не растягивать.
    var entryTarget = {};
    entries.forEach(function(e) { entryTarget[e.path] = e.target_bounds_mm; });
    var offenders = [];
    rows.forEach(function(r) {
        // Только листья: границы групп включают вспомогательные объекты
        // (рамка, линии стыка) и не являются габаритом изделия.
        if (r.aux || r.count !== 0 || (r.thickness !== null && r.thickness > 0)) return;
        var nb = entryTarget[r.path] || r.bounds;
        if (nb.min[axis] < target.min[axis] - 0.2 ||
                nb.max[axis] > target.max[axis] + 0.2) {
            offenders.push(r.name + ' [' + r.path + ']');
        }
    });
    if (offenders.length) {
        throw new Error('auto: fixed-size objects do not fit target: ' +
                        offenders.slice(0, 5).join('; '));
    }
    return {schema_version: 2, axis: axis, auto: true,
            source_bounds_mm: {min: before.min, max: before.max},
            target_bounds_mm: target, entries: entries};
}
