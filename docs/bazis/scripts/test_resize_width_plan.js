/* Standalone ES5 BAZIS API mock; not a CAD runtime test. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(process.argv[2] || __dirname + '/resize_width_plan.js', 'utf8');
const B = (min, max) => ({min, max});
function object(name, box, panelSize, children = []) {
    let b = structuredClone(box);
    const o = {Name: name, Objects: children, Count: children.length,
        get GabMin() { return {x:b.min[0], y:b.min[1], z:b.min[2]}; },
        get GabMax() { return {x:b.max[0], y:b.max[1], z:b.max[2]}; },
        TranslateGCS(v) { const a = [v.x,v.y,v.z]; b.min = b.min.map((n,i)=>n+a[i]); b.max = b.max.map((n,i)=>n+a[i]); children.forEach(c=>c.TranslateGCS(v)); },
        Build() {}, MaterialName:'mock', Butts:{Count:2}, GMin:{x:0,y:0,z:0}};
    if(panelSize) {
        [o.ContourWidth,o.ContourHeight,o.Thickness]=panelSize;
        o.Contour={Fit(x,y,x2,y2){b.max[0]+=x2-x-o.ContourWidth; o.ContourWidth=x2-x; o.ContourHeight=y2-y;}};
    }
    return o;
}
function fixture(opts={}) {
    const left=object('left',B([0,0,0],[16,858,600]),[600,858,16]);
    const right=object('right',B([584,0,0],[600,858,600]),[600,858,16]);
    const top=object('top',B([0,842,0],[600,858,600]),[600,600,16]);
    const screw=object('screw',B([585,10,10],[595,20,20]));
    const group=object('hardware',B([585,10,10],[595,20,20]),null,[screw]);
    const objects=[left,right,top,group];
    const Model={Objects:objects,Count:objects.length,forEachPanel(cb){objects.filter(o=>o.Thickness).forEach(cb);}};
    const entry=(i,o,target,size)=>({path:'model.'+i,kind:size?'panel':'rigid',source_name:o.Name,
        source_bounds_mm:B([o.GabMin.x,o.GabMin.y,o.GabMin.z],[o.GabMax.x,o.GabMax.y,o.GabMax.z]),target_bounds_mm:target,
        ...(size?{source_size_mm:[o.ContourWidth,o.ContourHeight,o.Thickness],target_size_mm:size}:{})});
    const plan={schema_version:1,source_bounds_mm:B([0,0,0],[600,858,600]),target_bounds_mm:B([0,0,0],[650,858,600]),entries:[
        entry(0,left,B([0,0,0],[16,858,600]),[600,858,16]),
        entry(1,right,B([634,0,0],[650,858,600]),[600,858,16]),
        entry(2,top,B([0,842,0],[650,858,600]),[650,600,16]),
        entry(3,group,B([635,10,10],[645,20,20]))]};
    let saves=0,loads=0;
    const sandbox={Model,NewVector:(x,y,z)=>({x,y,z}),SaveModel(){saves++;},LoadModel(){loads++;if(opts.reloadDrift) screw.TranslateGCS({x:1,y:0,z:0});}};
    vm.createContext(sandbox); vm.runInContext(code,sandbox);
    const run=()=>sandbox.applyResizeWidthPlan(plan,'candidate.b3d');
    return {plan,run,get saves(){return saves;},get loads(){return loads;}};
}
let total=0;
function test(name, fn) { fn(); total++; console.log('PASS', name); }
test('width grows, depth unchanged, right side and hardware move once',()=>{const f=fixture();const r=f.run();assert.equal(r.after_reload.bounds_mm.max[0],650);assert.equal(r.after_reload.bounds_mm.max[2],600);assert.equal(r.after_reload.panel_count,3);assert.equal(r.after_reload.object_count,5);assert.equal(r.production_verified,false);assert.equal(f.saves,1);assert.equal(f.loads,1);});
test('wrong source identity rejected before save',()=>{const f=fixture();f.plan.entries[0].source_name='wrong';assert.throws(f.run,/source identity/);assert.equal(f.saves,0);});
test('parent and child cannot both be moved',()=>{const f=fixture();f.plan.entries.push({path:'model.3.0',kind:'rigid',source_name:'screw',source_bounds_mm:B([585,10,10],[595,20,20]),target_bounds_mm:B([635,10,10],[645,20,20])});assert.throws(f.run,/overlapping/);assert.equal(f.saves,0);});
test('missing panel rejected before save',()=>{const f=fixture();f.plan.entries.shift();assert.throws(f.run,/every panel/);assert.equal(f.saves,0);});
test('depth drift rejected before save',()=>{const f=fixture();f.plan.entries[2].target_bounds_mm.max[2]=700;assert.throws(f.run,/non-width/);assert.equal(f.saves,0);});
test('reload descendant drift rejected',()=>{const f=fixture({reloadDrift:true});assert.throws(f.run,/after_reload: unexpected object displacement/);assert.equal(f.saves,1);});
console.log("6 tests passed (mock API, not BAZIS)");
