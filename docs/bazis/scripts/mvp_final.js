var out="C:/Users/Public/BazisGateway/outbox/mvp_final.json";
var path="C:/Users/Public/BazisGateway/mvp_final.b3d";
var specs=[{id:"door",p:"C:/Users/Public/BazisGateway/module_door.b3d",x:0},{id:"drawer",p:"C:/Users/Public/BazisGateway/module_drawer.b3d",x:620},{id:"tall",p:"C:/Users/Public/BazisGateway/module_tall.b3d",x:1240}];
var r={status:"start",modules:[]};
function collect(o,arr){var t=null;try{t=o.Thickness;}catch(e){};if(t!==null&&t!==undefined){try{arr.push({name:String(o.Name),w:o.ContourWidth,h:o.ContourHeight,t:t,material:String(o.MaterialName),gx:o.GabMin.x,gy:o.GabMin.y,gz:o.GabMin.z,gex:o.GabMax.x});}catch(e){};return;}var n=0;try{n=o.Count||0;}catch(e){};for(var i=0;i<n;i++){try{collect(o.Objects[i],arr);}catch(e){}}}
function all(){var a=[];Model.forEachPanel(function(p){a.push({name:String(p.Name),w:p.ContourWidth,h:p.ContourHeight,t:p.Thickness,material:String(p.MaterialName),gx:p.GabMin.x,gy:p.GabMin.y,gz:p.GabMin.z,gex:p.GabMax.x});});return a;}
try{
 NewModel(); system.writeTextFile("C:/Users/Public/BazisGateway/outbox/mvp_final_marker.txt","new");
 for(var i=0;i<specs.length;i++){
  var m={id:specs[i].id,panels:[]}; var b=AddBlock("Final_"+specs[i].id); b.Load(specs[i].p); b.Build();
  b.TranslateGCS(NewVector(specs[i].x,0,0)); Model.Add(b); collect(b,m.panels);
  m.count=m.panels.length; m.gmin=Math.min.apply(null,m.panels.map(function(q){return q.gx;})); m.gmax=Math.max.apply(null,m.panels.map(function(q){return q.gex;}));
  r.modules.push(m);
 }
 r.beforeSavePanels=all().length;
 SaveModel(path); r.saved=true;
 LoadModel(path); var loaded=all(); r.loadedPanels=loaded.length; r.loadedGmin=Math.min.apply(null,loaded.map(function(q){return q.gx;})); r.loadedGmax=Math.max.apply(null,loaded.map(function(q){return q.gex;}));
 r.status="success";
}catch(e){r.status="error";r.message=String(e);}
system.writeTextFile(out,JSON.stringify(r,null,2));
