var out="C:/Users/Public/BazisGateway/outbox/probe_add.json";
var path="C:/Users/Public/BazisGateway/mvp_add.b3d";
var r={status:"start"};
function countPanels(){var n=0;Model.forEachPanel(function(p){n++;});return n;}
try{
 r.beforeCount=Model.Count; r.beforePanels=countPanels();
 var b=AddBlock("AddProbe"); b.Load("C:/Users/Public/BazisGateway/module_drawer.b3d"); b.Build();
 r.blockCount=b.Count;
 r.addResult=String(Model.Add(b));
 r.afterCount=Model.Count; r.afterPanels=countPanels();
 SaveModel(path);
 r.saved=true;
 LoadModel(path);
 r.loadedCount=Model.Count; r.loadedPanels=countPanels();
 r.status="success";
}catch(e){r.status="error";r.message=String(e);}
system.writeTextFile(out,JSON.stringify(r,null,2));
