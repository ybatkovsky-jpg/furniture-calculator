var out="C:/Users/Public/BazisGateway/outbox/probe_resize3.json";
var specs=[{id:"door",p:"C:/Users/Public/BazisGateway/module_door.b3d"},{id:"drawer",p:"C:/Users/Public/BazisGateway/module_drawer.b3d"},{id:"tall",p:"C:/Users/Public/BazisGateway/module_tall.b3d"}];
var r={status:"start",modules:[]};
function collect(o,arr){var t=null;try{t=o.Thickness;}catch(e){};if(t!==null&&t!==undefined){try{arr.push({w:o.ContourWidth,h:o.ContourHeight,t:t});}catch(e){};return;}var n=0;try{n=o.Count||0;}catch(e){};for(var i=0;i<n;i++){try{collect(o.Objects[i],arr);}catch(e){}}}
for(var i=0;i<specs.length;i++){
 var m={id:specs[i].id};
 try{var b=AddBlock("R3_"+specs[i].id);b.Load(specs[i].p);b.Build();m.before={x:b.GSize.x,y:b.GSize.y,z:b.GSize.z};var a=[];collect(b,a);m.beforePanels=a.length;m.isElastic=b.IsElastic();b.ElasticResize(NewVector(b.GSize.x+100,b.GSize.y,b.GSize.z-30));m.after={x:b.GSize.x,y:b.GSize.y,z:b.GSize.z};var c=[];collect(b,c);m.afterPanels=c.length;m.sample={before:a.slice(0,3),after:c.slice(0,3)};m.status="success";}catch(e){m.status="error";m.message=String(e);}
 r.modules.push(m);
}
r.status="done";system.writeTextFile(out,JSON.stringify(r,null,2));
