/* Export the current Mode as the same object list as the `tree` operation.
   Used by one-shot resize jobs so tree -> resize -> reload -> tree can run in
   one BAZIS process instead of three separate launches. */
function exportTreeObjects() {
    var out = [];
    function walkNode(o, path, depth) {
        var node = {path: path, depth: depth, name: "?", type: "?", count: null,
                    thickness: null, material: null};
        try { node.name = String(o.Name); } catch (e) {}
        try { node.type = String(o.ElType); } catch (e) {}
        try { node.thickness = o.Thickness; } catch (e) {}
        try { node.material = String(o.MaterialName); } catch (e) {}
        try { node.w = o.ContourWidth; node.h = o.ContourHeight; } catch (e) {}
        try {
            var c = o.Contour;
            if (c && c.Count) {
                node.contour = [];
                for (var k = 0; k < c.Count; k++) {
                    try { node.contour.push({len: c.Objects[k].ObjLength()}); }
                    catch (e) { node.contour.push({len: null}); }
                }
            }
        } catch (e) {}
        try {
            var butts = o.Butts;
            if (butts && butts.Count) {
                node.butts = [];
                for (var b = 0; b < butts.Count; b++) {
                    try {
                        var bt = butts[b];
                        node.butts.push({sign: String(bt.Sign), material: String(bt.Material),
                                         thickness: bt.Thickness, width: bt.Width, elem: bt.ElemIndex});
                    } catch (e) {}
                }
            }
        } catch (e) {}
        try {
            var hs = o.Holes;
            if (hs && hs.Count) {
                node.holes = [];
                for (var hh = 0; hh < hs.Count; hh++) {
                    try { node.holes.push({d: hs.Holes[hh].Diameter, depth: hs.Holes[hh].Depth}); }
                    catch (e) {}
                }
            }
        } catch (e) {}
        try { var cs = o.Cuts; if (cs && cs.Count) { node.cuts = cs.Count; } } catch (e) {}
        try { node.gx = o.GabMin.x; node.gy = o.GabMin.y; node.gz = o.GabMin.z; } catch (e) {}
        try {
            var lo = o.GabMin, hi = o.GabMax;
            node.bounds_mm = {min: [lo.x, lo.y, lo.z], max: [hi.x, hi.y, hi.z]};
        } catch (e) { node.bounds_error = String(e); }
        try { node.count = o.Count || 0; } catch (e) {}
        out.push(node);
        var n = 0; try { n = o.Count || 0; } catch (e) {}
        if (depth < 12) {
            for (var i = 0; i < n; i++) {
                try { walkNode(o.Objects[i], path + "." + i, depth + 1); } catch (e) {}
            }
        }
    }
    walkNode(Model, "model", 0);
    return out;
}
