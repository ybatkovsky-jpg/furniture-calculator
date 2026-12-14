/* Diagnostic width edit for arbitrary construction types. BAZIS Script API;
   no automatic production approval.

   schema_version 2 adds:
   - axis (0 = X, 1 = Y): the axis along which the module's width grows;
   - per-panel growth 0..delta and per-object shift 0..delta (so two doors can
     share the increase and keep their gap);
   - panel dimension mapping by measured span, not by assuming global X;
   - new-overlap and door-gap checks, so a "successful" save cannot contain
     overlapping doors or changed gaps.

   schema_version 1 (axis = X, each panel grows 0 or delta) stays readable.
*/
function applyResizeWidthPlan(plan, savePath) {
    var tol = 0.1;
    var gapTol = 0.5;
    function fail(msg) { throw new Error(msg); }
    function finite(v) { return typeof v === 'number' && isFinite(v); }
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
        try { return bounds(Model); } catch (e) {
            if (!Model.Count) fail('model has no measurable objects');
            var b = bounds(Model.Objects[0]);
            for (var i = 1; i < Model.Count; i++) {
                var c = bounds(Model.Objects[i]);
                for (var k = 0; k < 3; k++) {
                    b.min[k] = Math.min(b.min[k], c.min[k]);
                    b.max[k] = Math.max(b.max[k], c.max[k]);
                }
            }
            return b;
        }
    }
    function snapshot() {
        var rows = {};
        function walk(o, path) {
            var measured = null;
            try { measured = bounds(o); } catch (e) {}
            rows[path] = {name: String(o.Name), count: o.Count || 0, bounds: measured};
            for (var i = 0; i < rows[path].count; i++) walk(o.Objects[i], path + '.' + i);
        }
        for (var i = 0; i < Model.Count; i++) walk(Model.Objects[i], 'model.' + i);
        return rows;
    }
    function material(o) { return String(o.MaterialName); }
    function edgeCount(o) { try { return o.Butts.Count; } catch (e) { return null; } }
    if (!plan || (plan.schema_version !== 1 && plan.schema_version !== 2) ||
            !Array.isArray(plan.entries) || !plan.entries.length) fail('invalid resize plan');
    var axis = plan.schema_version === 2 ? Number(plan.axis) : 0;
    if (axis !== 0 && axis !== 1) fail('only X or Y width growth supported');
    var others = [0, 1, 2].filter(function(a) { return a !== axis; });
    var before = box(plan.source_bounds_mm), target = box(plan.target_bounds_mm);
    var delta = span(target, axis) - span(before, axis);
    if (!finite(delta) || delta <= 0) fail('only positive width growth supported');
    for (var k = 0; k < 3; k++) {
        if (k === axis) continue;
        if (!same(before.min[k], target.min[k]) || !same(before.max[k], target.max[k])) {
            fail('only width growth supported: other axes must not change');
        }
    }
    if (!equalBox(modelBounds(), before)) fail('source model bounds mismatch');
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
        if (!finite(dx) || !finite(grow) || dx < -tol || grow < -tol || dx > delta + tol || grow > delta + tol ||
                dx + grow > delta + tol) fail('non-width transformation: ' + entry.path);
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
                // Square panel (например, столешница 600×600): шириной считаем
                // ContourWidth, как в проверенном плане 650. Если локальная
                // ось на самом деле другая, verify поймает расхождение bounds
                // до сохранения.
                if (wAligned) {
                    if (!same(t[0], s[0] + grow) || !same(t[1], s[1])) fail('panel width growth mismatch: ' + entry.path);
                    state.growDimension = 'width';
                } else {
                    if (!same(t[1], s[1] + grow) || !same(t[0], s[0])) fail('panel height growth mismatch: ' + entry.path);
                    state.growDimension = 'height';
                }
            }
            state.material = material(o); state.edges = edgeCount(o);
        } else if (entry.kind === 'rigid') {
            if (!same(span(src, axis), span(dst, axis))) fail('rigid group cannot resize');
            // A rigid group may contain fittings, not sheet panels.
            function containsSheet(node) {
                try { if (finite(node.Thickness) && node.Thickness > 0 && node.Thickness <= 60) return true; } catch (e) {}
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
        if (panelsCount !== actualPanels || !equalBox(modelBounds(), target)) fail(stage + ': model bounds/count mismatch');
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
