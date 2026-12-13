var outPath = "C:/Users/Public/BazisGateway/outbox/probe_load.json";
var modelPath = "C:/Users/Public/BazisGateway/probe_model.b3d";
var modulePath = "C:/Users/Public/BazisGateway/module.b3d";
var errors = [];
var loaded = 0;
try {
    NewModel();
    var b = AddBlock("ProbeBlock");
    var obj = b.Load(modulePath);
    loaded = 1;
    b.Build();
    var panels = [];
    Model.forEachPanel(function(p) {
        panels.push({name:p.Name, width:p.GSize.x, height:p.GSize.y,
                     thickness:p.Thickness, material:p.MaterialName});
    });
    SaveModel(modelPath);
    system.writeTextFile(outPath, JSON.stringify({status:"success", loaded:loaded,
        blockCount:b.Count, objects:b.Objects.length, panels:panels}, null, 2));
} catch (e) {
    system.writeTextFile(outPath, JSON.stringify({status:"error", message:String(e),
        loaded:loaded, errors:errors}, null, 2));
}
