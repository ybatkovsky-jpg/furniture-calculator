var outPath="C:/Users/Public/BazisGateway/outbox/probe_panels3.json";
var specs=[{id:"door",path:"C:/Users/Public/BazisGateway/module_door.b3d"},{id:"drawer",path:"C:/Users/Public/BazisGateway/module_drawer.b3d"},{id:"tall",path:"C:/Users/Public/BazisGateway/module_tall.b3d"}];
var result={status:"start",modules:[],errors:[]};
function collect(o,out){
 var t=null; try{t=o.Thickness;}catch(e){}
 if(t!==null && t!==undefined){
   try{out.push({name:String(o.Name), w:o.ContourWidth, h:o.ContourHeight, t:t,
     material:String(o.MaterialName), x:o.Position.x, y:o.Position.y, z:o.Position.z,
     gx:o.GSize.x, gy:o.GSize.y, gz:o.GSize.z});}catch(e){result.errors.push("panel:"+e);}
   return;
 }
 var n=0; try{n=o.Count||0;}catch(e){}
 for(var i=0;i<n;i++){try{collect(o.Objects[i],out);}catch(e){result.errors.push("walk:"+e);}}
}
for(var s=0;s<specs.length;s++){
 var info={id:specs[s].id,panels:[]};
 try{
  var b=AddBlock("P_"+specs[s].id); b.Load(specs[s].path); b.Build();
  var m=b.Objects[1];
  info.count=m.Count; info.isElastic=b.IsElastic();
  info.size={x:m.GSize.x,y:m.GSize.y,z:m.GSize.z};
  collect(m,info.panels);
  info.panelCount=info.panels.length;
  info.unique=[]; var seen={};
  for(var p=0;p<info.panels.length;p++){var q=info.panels[p];var k=[q.name,q.w,q.h,q.t,q.material].join("|");if(!seen[k]){seen[k]=1;info.unique.push(q);}}
  info.uniqueCount=info.unique.length;
 }catch(e){info.error=String(e);}
 result.modules.push(info);
}
result.status="done"; system.writeTextFile(outPath,JSON.stringify(result,null,2));
