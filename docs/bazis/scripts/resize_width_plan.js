/* Diagnostic width-only edit. BAZIS Script API; no automatic production approval. */
function applyResizeWidthPlan(plan, savePath) {
    var tol = 0.1;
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
    if (!plan || plan.schema_version !== 1 || !Array.isArray(plan.entries) || !plan.entries.length) fail('invalid resize plan');
    var before = box(plan.source_bounds_mm), target = box(plan.target_bounds_mm);
    var delta = span(target, 0) - span(before, 0);
    if (!finite(delta) || delta <= 0 || !equalVec(before.min, target.min) ||
            !same(before.max[1], target.max[1]) || !same(before.max[2], target.max[2])) fail('only positive X-width growth supported');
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
        var dx = dst.min[0] - src.min[0];
        if (dx < -tol || dx > delta + tol || !same(src.min[1], dst.min[1]) || !same(src.min[2], dst.min[2]) ||
                !same(src.max[1], dst.max[1]) || !same(src.max[2], dst.max[2])) fail('non-width transformation: ' + entry.path);
        var state = {entry: entry, object: o, material: null, edges: null};
        if (entry.kind === 'panel') {
            expectedPanels++;
            var s = vector(entry.source_size_mm), t = vector(entry.target_size_mm);
            if (!equalVec(size(o), s) || s.some(function(v) { return v <= 0; }) || t.some(function(v) { return v <= 0; }) ||
                    !same(s[1], t[1]) || !same(s[2], t[2])) fail('invalid panel dimensions: ' + entry.path);
            var dw = t[0] - s[0];
            if ((!same(dw, 0) && !same(dw, delta)) || !same(span(dst, 0) - span(src, 0), dw)) fail('panel width/bounds mismatch: ' + entry.path);
            if (!same(dw, 0) && !same(span(src, 0), s[0])) fail('contour width not aligned with X: ' + entry.path);
            state.material = material(o); state.edges = edgeCount(o);
        } else if (entry.kind === 'rigid') {
            if (!same(span(src, 0), span(dst, 0))) fail('rigid group cannot resize');
            // A rigid group may contain fittings, not sheet panels.
            function containsPanel(node) {
                try { if (finite(node.Thickness) && node.Thickness > 0) return true; } catch (e) {}
                for (var j = 0; j < (node.Count || 0); j++) if (containsPanel(node.Objects[j])) return true;
                return false;
            }
            if (containsPanel(o)) fail('rigid path contains panel: ' + entry.path);
        } else fail('unknown entry kind');
        states.push(state);
    });
    if (expectedPanels !== actualPanels) fail('not every panel is explicitly listed');
    var original = snapshot();
    states.forEach(function(state) {
        var entry = state.entry, o = state.object;
        if (entry.kind === 'panel' && !same(entry.source_size_mm[0], entry.target_size_mm[0])) {
            var local = o.GMin;
            o.Contour.Fit(local.x, local.y, local.x + entry.target_size_mm[0], local.y + entry.target_size_mm[1]);
            o.Build();
        }
        var now = bounds(o), dst = entry.target_bounds_mm;
        var move = dst.min.map(function(v, i) { return v - now.min[i]; });
        if (move.some(function(v) { return Math.abs(v) > tol; })) o.TranslateGCS(NewVector(move[0], move[1], move[2]));
    });
    function verify(stage) {
        var rows = [], panels = 0;
        Model.forEachPanel(function(p) { panels++; });
        if (panels !== actualPanels || !equalBox(modelBounds(), target)) fail(stage + ': model bounds/count mismatch');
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
            var dx = related ? related.target_bounds_mm.min[0] - related.source_bounds_mm.min[0] : 0;
            var shifted = {min: a.bounds.min.slice(), max: a.bounds.max.slice()};
            shifted.min[0] += dx; shifted.max[0] += dx;
            if (!equalBox(shifted, b.bounds)) fail(stage + ': unexpected object displacement: ' + path);
        });
        return {stage: stage, bounds_mm: modelBounds(), panel_count: panels, object_count: keys.length,
                unmeasured_object_count: unmeasured, entries: rows};
    }
    var built = verify('before_save');
    SaveModel(savePath);
    LoadModel(savePath);
    var reloaded = verify('after_reload');
    return {diagnostic_only: true, production_verified: false, before_save: built, after_reload: reloaded};
}
