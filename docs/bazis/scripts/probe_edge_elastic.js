var out="C:/Users/Public/BazisGateway/outbox/probe_edge_elastic.json";
var r={status:"start",edges:[],panels:0};
function collect(o,arr){var t=null;try{t=o.Thickness;}catch(e){};if(t!==null&&t!==undefined){try{arr.push(o);}catch(e){};return;}var n=0;try{n=o.Count||0;}catch(e){};for(var i=0;i<n;i++){try{collect(o.Objects[i],arr);}catch(e){}}}
try{
 var b=AddBlock("EE"); b.Load("C:/Users/Public/BazisGateway/module_drawer.b3d"); b.Build();
 r.beforeSize={x:b.GSize.x,y:b.GSize.y,z:b.GSize.z}; r.isElastic=b.IsElastic();
 try{ var er=b.ElasticResize(NewVector(700,820,520)); r.elasticCall="ok:"+String(er); }catch(e){r.elasticCall="error:"+String(e);}
 r.afterSize={x:b.GSize.x,y:b.GSize.y,z:b.GSize.z};
 var arr=[]; collect(b,arr); r.panels=arr.length;
 for(var i=0;i<arr.length && i<8;i++){
  var p=arr[i], e={name:String(p.Name),butts:null,items:[]};
  try{e.butts=p.Butts.Count;}catch(ex){e.butts="ERR:"+ex;}
  if(typeof e.butts==="number"){for(var j=0;j<e.butts;j++){try{var bt=p.Butts[j];e.items.push({thickness:bt.Thickness,width:bt.Width,material:String(bt.Material),sign:bt.Sign});}catch(ex){e.items.push({err:String(ex)});}}}
  r.edges.push(e);
 }
 r.status="success";
}catch(e){r.status="error";r.message=String(e);}
system.writeTextFile(out,JSON.stringify(r,null,2));
