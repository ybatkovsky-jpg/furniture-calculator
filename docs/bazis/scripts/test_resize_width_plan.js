/* Standalone ES5 BAZIS API mock; not a CAD runtime test.
   Covers schema_version 2: growth axis X/Y, shared door growth and gap checks. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync(process.argv[2] || __dirname + '/resize_width_plan.js', 'utf8');
const B = (min, max) => ({min, max});
function object(name, box, panelSize, children = [], map = [0, 1]) {
    let b = structuredClone(box);
    const o = {Name: name, Objects: children, Count: children.length,
        get GabMin() { return {x:b.min[0], y:b.min[1], z:b.min[2]}; },
        get GabMax() { return {x:b.max[0], y:b.max[1], z:b.max[2]}; },
        TranslateGCS(v) { const a = [v.x,v.y,v.z]; b.min = b.min.map((n,i)=>n+a[i]); b.max = b.max.map((n,i)=>n+a[i]); children.forEach(c=>c.TranslateGCS(v)); },
        Build() {}, MaterialName:'mock', Butts:{Count:2}, GMin:{x:0,y:0,z:0}};
    if(panelSize) {
        [o.ContourWidth,o.ContourHeight,o.Thickness]=panelSize;
        o.Contour={Fit(x,y,x2,y2){
            const cw=x2-x, ch=y2-y;
            b.max[map[0]] += cw-o.ContourWidth;
            b.max[map[1]] += ch-o.ContourHeight;
            o.ContourWidth=cw; o.ContourHeight=ch;
        }};
    }
    return o;
}
function build(objects, plan, opts={}) {
    if (opts.autoPlan) plan = opts.autoPlan;
    const Model={Objects:objects,Count:objects.length,forEachPanel(cb){objects.filter(o=>o.Thickness).forEach(cb);}};
    let saves=0,loads=0;
    const sandbox={Model,NewVector:(x,y,z)=>({x,y,z}),SaveModel(){saves++;},LoadModel(){loads++;if(opts.reloadDrift) objects[objects.length-1].TranslateGCS({x:1,y:0,z:0});}};
    vm.createContext(sandbox); vm.runInContext(code,sandbox);
    return {plan,run:()=>sandbox.applyResizeWidthPlan(plan,'candidate.b3d'),get saves(){return saves;},get loads(){return loads;}};
}
function entry(i,o,target,size) {
    return {path:'model.'+i,kind:size?'panel':'rigid',source_name:o.Name,
        source_bounds_mm:B([o.GabMin.x,o.GabMin.y,o.GabMin.z],[o.GabMax.x,o.GabMax.y,o.GabMax.z]),
        target_bounds_mm:target,
        ...(size?{source_size_mm:[o.ContourWidth,o.ContourHeight,o.Thickness],target_size_mm:size}:{})};
}
function xFixture(opts={}) {
    const left=object('left',B([0,0,0],[16,858,600]),[600,858,16],[],[2,1]);
    const right=object('right',B([584,0,0],[600,858,600]),[600,858,16],[],[2,1]);
    const top=object('top',B([0,842,0],[600,858,600]),[600,600,16],[],[0,2]);
    const screw=object('screw',B([585,10,10],[595,20,20]));
    const group=object('hardware',B([585,10,10],[595,20,20]),null,[screw]);
    const foot=object('foot',B([590,5,5],[600,15,15]));
    const objects=[left,right,top,group,foot];
    const plan={schema_version:2,axis:0,source_bounds_mm:B([0,0,0],[600,858,600]),target_bounds_mm:B([0,0,0],[650,858,600]),entries:[
        entry(0,left,B([0,0,0],[16,858,600]),[600,858,16]),
        entry(1,right,B([634,0,0],[650,858,600]),[600,858,16]),
        entry(2,top,B([0,842,0],[650,858,600]),[650,600,16]),
        entry(3,group,B([635,10,10],[645,20,20]))]};
    return build(objects, plan, opts);
}
function yFixture() {
    const left=object('left',B([0,0,0],[16,1080,346]),[1080,346,16],[],[1,2]);
    const right=object('right',B([384,0,0],[400,1080,346]),[1080,346,16],[],[1,2]);
    const d=[];
    for(let i=0;i<3;i++) d.push(object('door'+i,B([1.5,1.5+i*360,300],[398.5,358.5+i*360,316]),[397,357,16]));
    const g=17/3-0.0001; // 16.6666...
    const plan={schema_version:2,axis:1,source_bounds_mm:B([0,0,0],[400,1080,346]),target_bounds_mm:B([0,0,0],[400,1130,346]),entries:[
        entry(0,left,B([0,0,0],[16,1130,346]),[1130,346,16]),
        entry(1,right,B([384,0,0],[400,1130,346]),[1130,346,16]),
        entry(2,d[0],B([1.5,1.5,300],[398.5,375.1666667,316]),[397,373.6666667,16]),
        entry(3,d[1],B([1.5,378.1666667,300],[398.5,751.8333334,316]),[397,373.6666667,16]),
        entry(4,d[2],B([1.5,754.8333334,300],[398.5,1128.5,316]),[397,373.6666667,16])]};
    return build([left,right,...d], plan);
}
function xShrinkFixture() {
    const left=object('left',B([0,0,0],[16,858,600]),[600,858,16],[],[2,1]);
    const right=object('right',B([584,0,0],[600,858,600]),[600,858,16],[],[2,1]);
    const top=object('top',B([0,842,0],[600,858,600]),[600,600,16],[],[0,2]);
    const screw=object('screw',B([585,10,10],[595,20,20]));
    const group=object('hardware',B([585,10,10],[595,20,20]),null,[screw]);
    const plan={schema_version:2,axis:0,source_bounds_mm:B([0,0,0],[600,858,600]),target_bounds_mm:B([0,0,0],[550,858,600]),entries:[
        entry(0,left,B([0,0,0],[16,858,600]),[600,858,16]),
        entry(1,right,B([534,0,0],[550,858,600]),[600,858,16]),
        entry(2,top,B([0,842,0],[550,858,600]),[550,600,16]),
        entry(3,group,B([535,10,10],[545,20,20]))]};
    return build([left,right,top,group], plan);
}
function zFixture() {
    const left=object('sideL',B([0,0,0],[16,800,600]),[600,800,16],[],[2,1]);
    const right=object('sideR',B([384,0,0],[400,800,600]),[600,800,16],[],[2,1]);
    const top=object('top',B([0,792,0],[400,800,600]),[400,600,16],[],[0,2]);
    const door=object('door',B([0,0,584],[400,800,600]),[400,800,16]);
    const group=object('hardware',B([380,10,584],[390,20,600]));
    const plan={schema_version:2,axis:2,source_bounds_mm:B([0,0,0],[400,800,600]),target_bounds_mm:B([0,0,0],[400,800,550]),entries:[
        entry(0,left,B([0,0,0],[16,800,550]),[550,800,16]),
        entry(1,right,B([384,0,0],[400,800,550]),[550,800,16]),
        entry(2,top,B([0,792,0],[400,800,550]),[400,550,16]),
        entry(3,door,B([0,0,534],[400,800,550]),[400,800,16]),
        entry(4,group,B([380,10,534],[390,20,550]))]};
    return build([left,right,top,door,group], plan);
}
function frameFixture() {
    const left=object('left',B([0,0,0],[16,858,600]),[600,858,16],[],[2,1]);
    const right=object('right',B([584,0,0],[600,858,600]),[600,858,16],[],[2,1]);
    const top=object('top',B([0,842,0],[600,858,600]),[600,600,16],[],[0,2]);
    const frame=object('Габаритная рамка',B([0,0,0],[600,858,600]));
    const plan={schema_version:2,axis:0,source_bounds_mm:B([0,0,0],[600,858,600]),target_bounds_mm:B([0,0,0],[550,858,600]),entries:[
        entry(0,left,B([0,0,0],[16,858,600]),[600,858,16]),
        entry(1,right,B([534,0,0],[550,858,600]),[600,858,16]),
        entry(2,top,B([0,842,0],[550,858,600]),[550,600,16])]};
    return build([left,right,top,frame], plan);
}
let total=0;
function test(name, fn) { fn(); total++; console.log('PASS', name); }
test('X width grows, right side and hardware move once',()=>{const f=xFixture();const r=f.run();assert.equal(r.after_reload.bounds_mm.max[0],650);assert.equal(r.after_reload.bounds_mm.max[2],600);assert.equal(r.after_reload.panel_count,3);assert.equal(r.after_reload.object_count,6);assert.equal(r.production_verified,false);assert.equal(f.saves,1);assert.equal(f.loads,1);});
test('Y width grows on a rotated module',()=>{const f=yFixture();const r=f.run();assert.equal(r.axis,1);assert.equal(r.after_reload.bounds_mm.max[1],1130);assert.equal(r.after_reload.bounds_mm.max[0],400);assert.equal(r.after_reload.panel_count,5);});
test('wrong source identity rejected before save',()=>{const f=xFixture();f.plan.entries[0].source_name='wrong';assert.throws(f.run,/source identity/);assert.equal(f.saves,0);});
test('parent and child cannot both be moved',()=>{const f=xFixture();f.plan.entries.push({path:'model.3.0',kind:'rigid',source_name:'screw',source_bounds_mm:B([585,10,10],[595,20,20]),target_bounds_mm:B([635,10,10],[645,20,20])});assert.throws(f.run,/overlapping/);assert.equal(f.saves,0);});
test('missing panel rejected before save',()=>{const f=xFixture();f.plan.entries.shift();assert.throws(f.run,/every panel/);assert.equal(f.saves,0);});
test('depth drift rejected before save',()=>{const f=xFixture();f.plan.entries[2].target_bounds_mm.max[2]=700;assert.throws(f.run,/non-width/);assert.equal(f.saves,0);});
test('uneven door growth rejected (gap changed)',()=>{const f=yFixture();f.plan.entries[3].target_bounds_mm={min:[1.5,370,300],max:[398.5,743.6666667,316]};assert.throws(f.run,/gap changed|overlap/);assert.equal(f.saves,0);});
test('overlapping doors rejected',()=>{const f=yFixture();f.plan.entries[3].target_bounds_mm={min:[1.5,365,300],max:[398.5,738.6666667,316]};assert.throws(f.run,/overlap|gap/);assert.equal(f.saves,0);});
test('reload descendant drift rejected',()=>{const f=xFixture({reloadDrift:true});assert.throws(f.run,/after_reload: unexpected object displacement/);assert.equal(f.saves,1);});
test('negative delta shrinks width and moves hardware',()=>{const f=xShrinkFixture();const r=f.run();assert.equal(r.after_reload.bounds_mm.max[0],550);assert.equal(r.after_reload.bounds_mm.max[2],600);assert.equal(r.after_reload.panel_count,3);});
test('depth axis shrink resizes sides/shelves and moves the front',()=>{const f=zFixture();const r=f.run();assert.equal(r.after_reload.bounds_mm.max[2],550);assert.equal(r.after_reload.bounds_mm.max[0],400);assert.equal(r.after_reload.panel_count,4);});
test('auxiliary drawing frame is excluded from product bounds',()=>{const f=frameFixture();const r=f.run();assert.equal(r.after_reload.bounds_mm.max[0],550);assert.equal(r.after_reload.panel_count,3);});
test('auto plan derives growth and moves from the measured model',()=>{const f=xFixture({autoPlan:{schema_version:2,auto:true,axis:0,delta:50}});const r=f.run();assert.equal(r.after_reload.bounds_mm.max[0],650);assert.equal(r.after_reload.bounds_mm.max[2],600);assert.equal(r.after_reload.panel_count,3);});
console.log("13 tests passed (mock API, not BAZIS)");
