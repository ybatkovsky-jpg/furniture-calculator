# BazisGateway v2 — расширение существующего файлового шлюза.
# Не запускать параллельно со старым gateway.ps1.
$ErrorActionPreference = 'Stop'
$root = if ($env:BAZIS_GATEWAY_ROOT) { [IO.Path]::GetFullPath($env:BAZIS_GATEWAY_ROOT) } else { 'C:\Users\Public\BazisGateway' }
$exe = if ($env:BAZIS_EXE) { [IO.Path]::GetFullPath($env:BAZIS_EXE) } else { 'C:\Program Files (x86)\BazisSoft\Bazis\Bazis.exe' }
$libraryRoot = if ($env:BAZIS_LIBRARY_ROOT) { [IO.Path]::GetFullPath($env:BAZIS_LIBRARY_ROOT) } else { 'D:\BazisMebel' }
$allowedRoots = @($root, $libraryRoot)
New-Item -ItemType Directory -Force $root | Out-Null
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "BAZIS executable not found" }
$outputRoot = Join-Path $root 'output'
$timeoutSec = 300
$logPath = Join-Path $root 'gateway.log'
$statusPath = Join-Path $root 'status.json'

foreach ($dir in @('inbox','outbox','processing','errors','scripts')) {
    New-Item -ItemType Directory -Force (Join-Path $root $dir) | Out-Null
}

function Write-Log([string]$message) {
    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $message
    Add-Content -Path $logPath -Value $line -Encoding UTF8
}

function Set-Status([string]$state, [string]$job = '') {
    @{ state = $state; job = $job; updated = (Get-Date).ToString('o') } |
        ConvertTo-Json | Set-Content $statusPath -Encoding UTF8
}

function Test-AllowedPath([string]$path) {
    if ([string]::IsNullOrWhiteSpace($path)) { return $false }
    $full = [IO.Path]::GetFullPath($path)
    foreach ($base in $allowedRoots) {
        $b = [IO.Path]::GetFullPath($base).TrimEnd('\') + '\'
        if ($full.StartsWith($b, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    return $false
}

function Test-OutputPath([string]$path) {
    if ([string]::IsNullOrWhiteSpace($path)) { return $false }
    $full = [IO.Path]::GetFullPath($path)
    $b = [IO.Path]::GetFullPath($outputRoot).TrimEnd('\') + '\'
    return $full.StartsWith($b, [StringComparison]::OrdinalIgnoreCase)
}

function Write-ErrorResult([string]$id, [string]$message) {
    $payload = @{ status = 'error'; error = $message } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $root "outbox\$id.json"), $payload, [Text.UTF8Encoding]::new($false))
}

function Get-AsciiPath([string]$path) {
    if ($path -notmatch '[^\x00-\x7F]') { return $path }
    $tmp = Join-Path $root 'temp'
    New-Item -ItemType Directory -Force $tmp | Out-Null
    $dest = Join-Path $tmp ((Split-Path $path -Leaf) -replace '[^\x00-\x7F]', '_')
    $dest = Join-Path $tmp ([guid]::NewGuid().ToString('N') + '_' + (Split-Path $dest -Leaf))
    Copy-Item -LiteralPath $path -Destination $dest -Force
    return $dest
}

function Recover-Processing {
    Get-ChildItem (Join-Path $root 'processing') -Filter '*.json' -ErrorAction SilentlyContinue | ForEach-Object {
        $target = Join-Path $root "errors\$($_.Name)"
        Move-Item $_.FullName $target -Force
        Write-Log "recovered stale job -> errors/$($_.Name)"
    }
}

function Build-Script([string]$id, $job) {
    $resultPath = (Join-Path $root "outbox\$id.json").Replace('\','/')
    $operation = if ($job.operation) { [string]$job.operation } else { 'extract' }
    $lines = @(
        'var outPath = "' + $resultPath + '";',
        'var result = {status:"start", job_id:"' + $id + '", operation:"' + $operation + '", modules:[], panels:[]};',
        'function collect(o, out) {',
        '  var t = null; try { t = o.Thickness; } catch(e) {}',
        '  if (t !== null && t !== undefined) {',
        '    try { out.push({name:String(o.Name), w:o.ContourWidth, h:o.ContourHeight,',
        '      t:t, material:String(o.MaterialName), gx:o.GabMin.x, gy:o.GabMin.y, gz:o.GabMin.z}); } catch(e) {}',
        '    return;',
        '  }',
        '  var n = 0; try { n = o.Count || 0; } catch(e) {}',
        '  for (var i=0;i<n;i++) { try { collect(o.Objects[i], out); } catch(e) {} }',
        '}',
        'try {'
    )
    if ($operation -eq 'module_resize_plan') {
        $source = [IO.Path]::GetFullPath([string]$job.path)
        $saveTo = [IO.Path]::GetFullPath([string]$job.save_to)
        if (-not (Test-AllowedPath $source)) { throw "source path not allowed" }
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed" }
        if ($source -ieq $saveTo -or (Test-Path -LiteralPath $saveTo)) { throw "candidate path must be new" }
        if ($saveTo -match '[^\x00-\x7F]') { throw "candidate output path must be ASCII" }
        if ([string]$job.source_sha256 -notmatch '^[a-fA-F0-9]{64}
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $delta = [double]$job.width_delta
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); var ps=[]; Model.forEachPanel(function(p){ps.push(p);}); var pairs=[];'
        $lines += 'var doorCount=0; for(var di=0;di<ps.length;di++){ if(Math.abs(ps[di].ContourHeight-717)<1){doorCount++;} } var doorSeen=0;'
        $lines += 'for(var i=0;i<ps.length;i++){ var p=ps[i]; var base=NewVector(p.GabMin.x,p.GabMin.y,p.GabMin.z); var c=AddCopy(p); try{Model.Add(c);}catch(e){} var w=p.ContourWidth, h=p.ContourHeight; var isDoor=Math.abs(h-717)<1; var dw=(isDoor && doorCount>1)?(w+' + $delta + '/doorCount):(w+' + $delta + '); if(i!==0&&i!==1){ var lm=p.GMin; c.Contour.Fit(lm.x,lm.y,lm.x+dw,lm.y+h); } c.Build(); var nm=c.GabMin; var shift=isDoor?(doorSeen*(' + $delta + ')/doorCount):0; c.TranslateGCS(NewVector(base.x-nm.x+shift,base.y-nm.y,base.z-nm.z)); if(isDoor){doorSeen++;} try{Model.Add(c);}catch(e){} pairs.push({src:p,copy:c,i:i}); }'
        $lines += 'for(var j=0;j<pairs.length;j++){ try{DeleteObject(pairs[j].src);}catch(e){} }'
        $lines += 'try{ pairs[1].copy.TranslateGCS(NewVector(' + $delta + ',0,0)); }catch(e){}'
        $lines += 'function shiftHw(o){ var t=null; try{t=o.Thickness;}catch(e){} if(t===null||t===undefined){ try{ if(o.GabMin.x>=500 && o.GabMin.x<600){ o.TranslateGCS(NewVector(' + $delta + ',0,0)); } }catch(e){} } var n=0; try{n=o.Count||0;}catch(e){} for(var q=0;q<n;q++){ try{shiftHw(o.Objects[q]);}catch(e){} } } shiftHw(Model);'
        $lines += 'result.copies=pairs.map(function(x){return {i:x.i,w:x.copy.ContourWidth,h:x.copy.ContourHeight,material:String(x.copy.MaterialName),bt:x.copy.Butts.Count};}); result.copyCount=result.copies.length;'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'module_fit') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $delta = [double]$job.width_delta
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); var ps=[]; Model.forEachPanel(function(p){ps.push(p);});'
        $lines += 'var changed=[]; for(var i=0;i<ps.length;i++){ var p=ps[i]; if(i===0||i===1) continue; var w=p.ContourWidth, h=p.ContourHeight; var c=p.Contour; c.Fit(0,0,w+' + $delta + ',h); p.Build(); changed.push({i:i,name:String(p.Name),w:p.ContourWidth,h:p.ContourHeight,material:String(p.MaterialName),bt:p.Butts.Count}); }'
        $lines += 'result.changed=changed; result.changedCount=changed.length; SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'module_adapt') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $tw = [double]$job.width
        $th = [double]$job.height
        $td = [double]$job.depth
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $block = 'Adapt_' + [guid]::NewGuid().ToString('N').Substring(0,8)
        $lines += 'var b=AddBlock("' + $block + '"); b.Load("' + $source.Replace('\','/') + '"); b.Build(); b.ElasticResize(NewVector(' + $tw + ',' + $th + ',' + $td + ')); b.Build(); Model.Add(b);'
        $lines += 'var mp=[]; collect(b,mp); result.adapted={id:"' + $block + '",count:mp.length,panels:mp,target:{w:' + $tw + ',h:' + $th + ',d:' + $td + '}};'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'adapt') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $tw = [double]$job.width
        $th = [double]$job.height
        $mat = [string]$job.material
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        if ($tw -lt 100 -or $tw -gt 2000 -or $th -lt 100 -or $th -gt 2400) { throw "target size out of range" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); result.adapted=null;'
        $lines += 'function findPanel(o,mat){ var t=null; try{t=o.Thickness;}catch(e){} if(t!==null&&t!==undefined&&t>0){ if(!mat || String(o.MaterialName).indexOf(mat)>=0) return o; } var n=0; try{n=o.Count||0;}catch(e){} for(var i=0;i<n;i++){ try{ var r=findPanel(o.Objects[i],mat); if(r) return r; }catch(e){} } return null; }'
        $lines += 'var src=findPanel(Model,"' + $mat + '"); if(src){ var c=AddCopy(src); var cc=c.Contour; cc.Fit(0,0,' + $tw + ',' + $th + '); c.Build(); result.adapted={name:String(c.Name), w:c.ContourWidth, h:c.ContourHeight, t:c.Thickness, material:String(c.MaterialName), bt:c.Butts.Count}; }'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'clone') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); result.copied=[];'
        $lines += 'function clonePanels(o){ var t=null; try{t=o.Thickness;}catch(e){} if(t!==null&&t!==undefined){ try{ var c=AddCopy(o); result.copied.push({name:String(c.Name), material:String(c.MaterialName), bt:c.Butts.Count}); }catch(e){} return; } var n=0; try{n=o.Count||0;}catch(e){} for(var i=0;i<n;i++){ try{clonePanels(o.Objects[i]);}catch(e){} } }'
        $lines += 'clonePanels(Model); SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true; result.copyCount=result.copied.length;'
    }
    elseif ($operation -eq 'cabinet') {
        $w = [int]$job.width
        $h = [int]$job.height
        $d = [int]$job.depth
        $shelves = [int]$job.shelves
        $doors = [int]$job.doors
        if ($w -lt 300 -or $w -gt 1200 -or $h -lt 300 -or $h -gt 1200 -or $d -lt 200 -or $d -gt 800) {
            throw "cabinet dimensions out of range"
        }
        if ($shelves -lt 0 -or $shelves -gt 8 -or $doors -lt 0 -or $doors -gt 4) {
            throw "shelves/doors out of range"
        }
        $saveTo = [string]$job.save_to
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $name = 'Cabinet_' + $w + 'x' + $h + 'x' + $d
        $lines += 'var W=' + $w + ', H=' + $h + ', D=' + $d + ', T=16, N=' + $shelves + ', F=' + $doors + ';'
        $lines += 'var b=BeginBlock("' + $name + '");'
        $lines += 'var p;'
        $lines += 'p=AddVertPanel(0,0,D,H,0);'
        $lines += 'p=AddVertPanel(0,0,D,H,W-T);'
        $lines += 'p=AddHorizPanel(T,0,W-T,D,0);'
        $lines += 'p=AddHorizPanel(T,0,W-T,D,H-T);'
        $lines += 'for(var s=1;s<=N;s++){ var sy=T+(H-2*T)*s/(N+1); p=AddHorizPanel(T,0,W-T,D,sy); }'
        $lines += 'p=AddFrontPanel(0,0,W,H,D-T);'
        $lines += 'for(var f=0;f<F;f++){ var x1=W*f/F, x2=W*(f+1)/F; p=AddFrontPanel(x1,0,x2,H,0); }'
        $lines += 'EndBlock(); Model.Add(b); SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
        $lines += 'result.parameters={width:W,height:H,depth:D,shelves:N,doors:F};'
    }
    elseif ($operation -eq 'build' -or $operation -eq 'build_tree') {
        if ($job.geometry_contract -eq 1) {
            $lines += 'result.geometry_contract = 1;'
        }
        foreach ($m in @($job.modules)) {
            $path = [string]$m.path
            if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
            $path = Get-AsciiPath $path
            $x = [double]$m.x
            $y = if ($null -ne $m.y) { [double]$m.y } else { 0 }
            $z = if ($null -ne $m.z) { [double]$m.z } else { 0 }
            $block = 'Job_' + [guid]::NewGuid().ToString('N').Substring(0,8)
            $lines += 'var b = AddBlock("' + $block + '");'
            $lines += 'b.Load("' + $path.Replace('\','/') + '"); b.Build();'
            $lines += 'b.TranslateGCS(NewVector(' + $x + ',' + $y + ',' + $z + ')); Model.Add(b);'
            $lines += 'var mp = []; collect(b, mp); var rec={id:"' + $block + '",request_index:result.modules.length,count:mp.length,panels:mp};'
            $lines += 'try { var lo=b.GabMin, hi=b.GabMax; rec.bounds_mm={min:[lo.x,lo.y,lo.z],max:[hi.x,hi.y,hi.z]}; } catch(e) { rec.bounds_error=String(e); }'
            $lines += 'result.modules.push(rec);'
        }
        $saveTo = [string]$job.save_to
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved = true;'
        if ($operation -eq 'build_tree') {
            $lines += 'result.objects = [];'
            $lines += 'function walkNode(o, path, depth) {'
            $lines += '  var node = {path:path, depth:depth, name:"?", type:"?", count:null, thickness:null, material:null};'
            $lines += '  try { node.name = String(o.Name); } catch(e) {}'
            $lines += '  try { node.type = String(o.ElType); } catch(e) {}'
            $lines += '  try { node.thickness = o.Thickness; } catch(e) {}'
            $lines += '  try { node.material = String(o.MaterialName); } catch(e) {}'
            $lines += '  try { node.w = o.ContourWidth; node.h = o.ContourHeight; } catch(e) {}'
            $lines += '  try { var c = o.Contour; if (c && c.Count) { node.contour = []; for (var k=0;k<c.Count;k++) { try { node.contour.push({len:c.Objects[k].ObjLength()}); } catch(e) { node.contour.push({len:null}); } } } } catch(e) {}'
            $lines += '  try { var butts = o.Butts; if (butts && butts.Count) { node.butts = []; for (var b=0;b<butts.Count;b++) { try { var bt=butts[b]; node.butts.push({sign:String(bt.Sign), material:String(bt.Material), thickness:bt.Thickness, width:bt.Width, elem:bt.ElemIndex}); } catch(e) {} } } } catch(e) {}'
        $lines += '  try { var hs=o.Holes; if(hs && hs.Count){ node.holes=[]; for(var hh=0;hh<hs.Count;hh++){ try{node.holes.push({d:hs.Holes[hh].Diameter, depth:hs.Holes[hh].Depth});}catch(e){} } } } catch(e) {}'
        $lines += '  try { var cs=o.Cuts; if(cs && cs.Count){ node.cuts=cs.Count; } } catch(e) {}'
            $lines += '  result.objects.push(node);'
            $lines += '  var n = 0; try { n = o.Count || 0; } catch(e) {}'
            $lines += '  if (depth < 12) { for (var i=0;i<n;i++) { try { walkNode(o.Objects[i], path+"."+i, depth+1); } catch(e) {} } }'
            $lines += '}'
            $lines += 'walkNode(Model, "model", 0);'
        }
    }
    elseif ($operation -eq 'load') {
        $path = [string]$job.path
        if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
        $path = Get-AsciiPath $path
        $lines += 'LoadModel("' + $path.Replace('\','/') + '"); result.loaded = true;'
    }
    elseif ($operation -eq 'batch_load') {
        $lines += 'result.batches = [];'
        foreach ($pathValue in @($job.models)) {
            $path = [string]$pathValue
            if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
            $lines += 'LoadModel("' + $path.Replace('\','/') + '");'
            $lines += 'var batchPanels = []; Model.forEachPanel(function(p) { batchPanels.push({name:String(p.Name), w:p.ContourWidth, h:p.ContourHeight, t:p.Thickness, material:String(p.MaterialName), gx:p.GabMin.x, gy:p.GabMin.y, gz:p.GabMin.z}); });'
            $lines += 'result.batches.push({path:"' + $path.Replace('\','/') + '", count:batchPanels.length, panels:batchPanels});'
        }
        $lines += 'result.batchCount = result.batches.length;'
    }
    elseif ($operation -eq 'tree') {
        if ($job.path) {
            $treePath = [string]$job.path
            if (-not (Test-AllowedPath $treePath)) { throw "path not allowed: $treePath" }
            $treePath = Get-AsciiPath $treePath
            $lines += 'LoadModel("' + $treePath.Replace('\','/') + '"); result.loaded = true;'
        }
        $lines += 'result.objects = [];'
        $lines += 'function walkNode(o, path, depth) {'
        $lines += '  var node = {path:path, depth:depth, name:"?", type:"?", count:null, thickness:null, material:null};'
        $lines += '  try { node.name = String(o.Name); } catch(e) {}'
        $lines += '  try { node.type = String(o.ElType); } catch(e) {}'
        $lines += '  try { node.thickness = o.Thickness; } catch(e) {}'
        $lines += '  try { node.material = String(o.MaterialName); } catch(e) {}'
        $lines += '  try { node.w = o.ContourWidth; node.h = o.ContourHeight; } catch(e) {}'
        $lines += '  try { var c = o.Contour; if (c && c.Count) { node.contour = []; for (var k=0;k<c.Count;k++) { try { node.contour.push({len:c.Objects[k].ObjLength()}); } catch(e) { node.contour.push({len:null}); } } } } catch(e) {}'
        $lines += '  try { var butts = o.Butts; if (butts && butts.Count) { node.butts = []; for (var b=0;b<butts.Count;b++) { try { var bt=butts[b]; node.butts.push({sign:String(bt.Sign), material:String(bt.Material), thickness:bt.Thickness, width:bt.Width, elem:bt.ElemIndex}); } catch(e) {} } } } catch(e) {}'
        $lines += '  try { var hs=o.Holes; if(hs && hs.Count){ node.holes=[]; for(var hh=0;hh<hs.Count;hh++){ try{node.holes.push({d:hs.Holes[hh].Diameter, depth:hs.Holes[hh].Depth});}catch(e){} } } } catch(e) {}'
        $lines += '  try { var cs=o.Cuts; if(cs && cs.Count){ node.cuts=cs.Count; } } catch(e) {}'
        $lines += '  try { node.gx = o.GabMin.x; node.gy = o.GabMin.y; node.gz = o.GabMin.z; } catch(e) {}'
        $lines += '  try { var lo=o.GabMin, hi=o.GabMax; node.bounds_mm={min:[lo.x,lo.y,lo.z],max:[hi.x,hi.y,hi.z]}; } catch(e) { node.bounds_error=String(e); }'
        $lines += '  try { node.count = o.Count || 0; } catch(e) {}'
        $lines += '  result.objects.push(node);'
        $lines += '  var n = 0; try { n = o.Count || 0; } catch(e) {}'
        $lines += '  if (depth < 12) { for (var i=0;i<n;i++) { try { walkNode(o.Objects[i], path+"."+i, depth+1); } catch(e) {} } }'
        $lines += '}'
        $lines += 'walkNode(Model, "model", 0);'
    }
    elseif ($operation -ne 'extract') {
        throw "unsupported operation: $operation"
    }
    $lines += 'Model.forEachPanel(function(p) { result.panels.push({name:String(p.Name), w:p.ContourWidth, h:p.ContourHeight,'
    $lines += ' t:p.Thickness, material:String(p.MaterialName), gx:p.GabMin.x, gy:p.GabMin.y, gz:p.GabMin.z}); });'
    $lines += 'result.modelPanels = result.panels.length; result.status = "success";'
    $lines += '} catch(e) { result.status = "error"; result.error = String(e); }'
    $lines += 'system.writeTextFile(outPath, JSON.stringify(result, null, 2));'
    return ($lines -join "`r`n")
}

Recover-Processing
Write-Log 'gateway v2 started'
while ($true) {
    Set-Status 'idle'
    $jobFile = Get-ChildItem (Join-Path $root 'inbox') -Filter '*.json' -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $jobFile) { Start-Sleep -Seconds 1; continue }
    $id = $jobFile.BaseName
    $processing = Join-Path $root "processing\$id.json"
    try {
        Move-Item $jobFile.FullName $processing -Force
        $job = Get-Content $processing -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($id -notmatch '^[a-f0-9-]{8,64}$') { throw 'invalid job id' }
        $scriptPath = Join-Path $root "scripts\$id.js"
        Build-Script $id $job | Set-Content $scriptPath -Encoding ASCII
        Set-Status 'running' $id
        Write-Log "job $id start"
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exe
        $psi.Arguments = "--eval `"$scriptPath`""
        $psi.UseShellExecute = $false
        $psi.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
        $p = [System.Diagnostics.Process]::Start($psi)
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $resultPath = Join-Path $root "outbox\$id.json"
        while (!(Test-Path $resultPath) -and $timer.Elapsed.TotalSeconds -lt $timeoutSec) {
            Start-Sleep -Milliseconds 250
        }
        if (!(Test-Path $resultPath)) {
            if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
            throw "timeout ${timeoutSec}s"
        }
        if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
        $raw = [IO.File]::ReadAllBytes($resultPath)
        $text = [Text.Encoding]::GetEncoding(1251).GetString($raw)
        $parsed = $text | ConvertFrom-Json
        [IO.File]::WriteAllText($resultPath, ($parsed | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
        if ($parsed.status -ne 'success') { throw ([string]$parsed.error) }
        Remove-Item $processing -Force
        Write-Log "job $id success"
    } catch {
        Write-Log "job $id error: $($_.Exception.Message)"
        Write-ErrorResult $id $_.Exception.Message
        Move-Item $processing (Join-Path $root "errors\$id.json") -Force -ErrorAction SilentlyContinue
    }
}
) { throw "source_sha256 required" }
        if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ine [string]$job.source_sha256) { throw "source hash mismatch" }
        $source = Get-AsciiPath $source
        if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ine [string]$job.source_sha256) { throw "staged source hash mismatch" }
        if ($source -match '[^\x00-\x7F]') { throw "staged source path must be ASCII" }
        $planJson = $job.plan | ConvertTo-Json -Depth 20 -Compress
        $planJson = [regex]::Replace($planJson, '[^\x00-\x7F]', { param($m) '\u' + ('{0:x4}' -f [int][char]$m.Value) })
        $helper = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'resize_width_plan.js') -Raw -Encoding UTF8
        $lines += $helper
        $lines += 'LoadModel("' + $source.Replace('\','/') + '");'
        $lines += 'var resizePlan = ' + $planJson + ';'
        $lines += 'result.resize = applyResizeWidthPlan(resizePlan,"' + $saveTo.Replace('\','/') + '"); result.saved = true;'
    }
    elseif ($operation -eq 'module_copy_fit') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $delta = [double]$job.width_delta
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); var ps=[]; Model.forEachPanel(function(p){ps.push(p);}); var pairs=[];'
        $lines += 'var doorCount=0; for(var di=0;di<ps.length;di++){ if(Math.abs(ps[di].ContourHeight-717)<1){doorCount++;} } var doorSeen=0;'
        $lines += 'for(var i=0;i<ps.length;i++){ var p=ps[i]; var base=NewVector(p.GabMin.x,p.GabMin.y,p.GabMin.z); var c=AddCopy(p); try{Model.Add(c);}catch(e){} var w=p.ContourWidth, h=p.ContourHeight; var isDoor=Math.abs(h-717)<1; var dw=(isDoor && doorCount>1)?(w+' + $delta + '/doorCount):(w+' + $delta + '); if(i!==0&&i!==1){ var lm=p.GMin; c.Contour.Fit(lm.x,lm.y,lm.x+dw,lm.y+h); } c.Build(); var nm=c.GabMin; var shift=isDoor?(doorSeen*(' + $delta + ')/doorCount):0; c.TranslateGCS(NewVector(base.x-nm.x+shift,base.y-nm.y,base.z-nm.z)); if(isDoor){doorSeen++;} try{Model.Add(c);}catch(e){} pairs.push({src:p,copy:c,i:i}); }'
        $lines += 'for(var j=0;j<pairs.length;j++){ try{DeleteObject(pairs[j].src);}catch(e){} }'
        $lines += 'try{ pairs[1].copy.TranslateGCS(NewVector(' + $delta + ',0,0)); }catch(e){}'
        $lines += 'function shiftHw(o){ var t=null; try{t=o.Thickness;}catch(e){} if(t===null||t===undefined){ try{ if(o.GabMin.x>=500 && o.GabMin.x<600){ o.TranslateGCS(NewVector(' + $delta + ',0,0)); } }catch(e){} } var n=0; try{n=o.Count||0;}catch(e){} for(var q=0;q<n;q++){ try{shiftHw(o.Objects[q]);}catch(e){} } } shiftHw(Model);'
        $lines += 'result.copies=pairs.map(function(x){return {i:x.i,w:x.copy.ContourWidth,h:x.copy.ContourHeight,material:String(x.copy.MaterialName),bt:x.copy.Butts.Count};}); result.copyCount=result.copies.length;'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'module_fit') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $delta = [double]$job.width_delta
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); var ps=[]; Model.forEachPanel(function(p){ps.push(p);});'
        $lines += 'var changed=[]; for(var i=0;i<ps.length;i++){ var p=ps[i]; if(i===0||i===1) continue; var w=p.ContourWidth, h=p.ContourHeight; var c=p.Contour; c.Fit(0,0,w+' + $delta + ',h); p.Build(); changed.push({i:i,name:String(p.Name),w:p.ContourWidth,h:p.ContourHeight,material:String(p.MaterialName),bt:p.Butts.Count}); }'
        $lines += 'result.changed=changed; result.changedCount=changed.length; SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'module_adapt') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $tw = [double]$job.width
        $th = [double]$job.height
        $td = [double]$job.depth
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $block = 'Adapt_' + [guid]::NewGuid().ToString('N').Substring(0,8)
        $lines += 'var b=AddBlock("' + $block + '"); b.Load("' + $source.Replace('\','/') + '"); b.Build(); b.ElasticResize(NewVector(' + $tw + ',' + $th + ',' + $td + ')); b.Build(); Model.Add(b);'
        $lines += 'var mp=[]; collect(b,mp); result.adapted={id:"' + $block + '",count:mp.length,panels:mp,target:{w:' + $tw + ',h:' + $th + ',d:' + $td + '}};'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'adapt') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        $tw = [double]$job.width
        $th = [double]$job.height
        $mat = [string]$job.material
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        if ($tw -lt 100 -or $tw -gt 2000 -or $th -lt 100 -or $th -gt 2400) { throw "target size out of range" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); result.adapted=null;'
        $lines += 'function findPanel(o,mat){ var t=null; try{t=o.Thickness;}catch(e){} if(t!==null&&t!==undefined&&t>0){ if(!mat || String(o.MaterialName).indexOf(mat)>=0) return o; } var n=0; try{n=o.Count||0;}catch(e){} for(var i=0;i<n;i++){ try{ var r=findPanel(o.Objects[i],mat); if(r) return r; }catch(e){} } return null; }'
        $lines += 'var src=findPanel(Model,"' + $mat + '"); if(src){ var c=AddCopy(src); var cc=c.Contour; cc.Fit(0,0,' + $tw + ',' + $th + '); c.Build(); result.adapted={name:String(c.Name), w:c.ContourWidth, h:c.ContourHeight, t:c.Thickness, material:String(c.MaterialName), bt:c.Butts.Count}; }'
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
    }
    elseif ($operation -eq 'clone') {
        $source = [string]$job.path
        $saveTo = [string]$job.save_to
        if (-not (Test-AllowedPath $source)) { throw "path not allowed: $source" }
        $source = Get-AsciiPath $source
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'LoadModel("' + $source.Replace('\','/') + '"); result.copied=[];'
        $lines += 'function clonePanels(o){ var t=null; try{t=o.Thickness;}catch(e){} if(t!==null&&t!==undefined){ try{ var c=AddCopy(o); result.copied.push({name:String(c.Name), material:String(c.MaterialName), bt:c.Butts.Count}); }catch(e){} return; } var n=0; try{n=o.Count||0;}catch(e){} for(var i=0;i<n;i++){ try{clonePanels(o.Objects[i]);}catch(e){} } }'
        $lines += 'clonePanels(Model); SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true; result.copyCount=result.copied.length;'
    }
    elseif ($operation -eq 'cabinet') {
        $w = [int]$job.width
        $h = [int]$job.height
        $d = [int]$job.depth
        $shelves = [int]$job.shelves
        $doors = [int]$job.doors
        if ($w -lt 300 -or $w -gt 1200 -or $h -lt 300 -or $h -gt 1200 -or $d -lt 200 -or $d -gt 800) {
            throw "cabinet dimensions out of range"
        }
        if ($shelves -lt 0 -or $shelves -gt 8 -or $doors -lt 0 -or $doors -gt 4) {
            throw "shelves/doors out of range"
        }
        $saveTo = [string]$job.save_to
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $name = 'Cabinet_' + $w + 'x' + $h + 'x' + $d
        $lines += 'var W=' + $w + ', H=' + $h + ', D=' + $d + ', T=16, N=' + $shelves + ', F=' + $doors + ';'
        $lines += 'var b=BeginBlock("' + $name + '");'
        $lines += 'var p;'
        $lines += 'p=AddVertPanel(0,0,D,H,0);'
        $lines += 'p=AddVertPanel(0,0,D,H,W-T);'
        $lines += 'p=AddHorizPanel(T,0,W-T,D,0);'
        $lines += 'p=AddHorizPanel(T,0,W-T,D,H-T);'
        $lines += 'for(var s=1;s<=N;s++){ var sy=T+(H-2*T)*s/(N+1); p=AddHorizPanel(T,0,W-T,D,sy); }'
        $lines += 'p=AddFrontPanel(0,0,W,H,D-T);'
        $lines += 'for(var f=0;f<F;f++){ var x1=W*f/F, x2=W*(f+1)/F; p=AddFrontPanel(x1,0,x2,H,0); }'
        $lines += 'EndBlock(); Model.Add(b); SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved=true;'
        $lines += 'result.parameters={width:W,height:H,depth:D,shelves:N,doors:F};'
    }
    elseif ($operation -eq 'build' -or $operation -eq 'build_tree') {
        if ($job.geometry_contract -eq 1) {
            $lines += 'result.geometry_contract = 1;'
        }
        foreach ($m in @($job.modules)) {
            $path = [string]$m.path
            if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
            $path = Get-AsciiPath $path
            $x = [double]$m.x
            $y = if ($null -ne $m.y) { [double]$m.y } else { 0 }
            $z = if ($null -ne $m.z) { [double]$m.z } else { 0 }
            $block = 'Job_' + [guid]::NewGuid().ToString('N').Substring(0,8)
            $lines += 'var b = AddBlock("' + $block + '");'
            $lines += 'b.Load("' + $path.Replace('\','/') + '"); b.Build();'
            $lines += 'b.TranslateGCS(NewVector(' + $x + ',' + $y + ',' + $z + ')); Model.Add(b);'
            $lines += 'var mp = []; collect(b, mp); var rec={id:"' + $block + '",request_index:result.modules.length,count:mp.length,panels:mp};'
            $lines += 'try { var lo=b.GabMin, hi=b.GabMax; rec.bounds_mm={min:[lo.x,lo.y,lo.z],max:[hi.x,hi.y,hi.z]}; } catch(e) { rec.bounds_error=String(e); }'
            $lines += 'result.modules.push(rec);'
        }
        $saveTo = [string]$job.save_to
        if (-not (Test-OutputPath $saveTo)) { throw "save_to not allowed: $saveTo" }
        $lines += 'SaveModel("' + $saveTo.Replace('\','/') + '"); result.saved = true;'
        if ($operation -eq 'build_tree') {
            $lines += 'result.objects = [];'
            $lines += 'function walkNode(o, path, depth) {'
            $lines += '  var node = {path:path, depth:depth, name:"?", type:"?", count:null, thickness:null, material:null};'
            $lines += '  try { node.name = String(o.Name); } catch(e) {}'
            $lines += '  try { node.type = String(o.ElType); } catch(e) {}'
            $lines += '  try { node.thickness = o.Thickness; } catch(e) {}'
            $lines += '  try { node.material = String(o.MaterialName); } catch(e) {}'
            $lines += '  try { node.w = o.ContourWidth; node.h = o.ContourHeight; } catch(e) {}'
            $lines += '  try { var c = o.Contour; if (c && c.Count) { node.contour = []; for (var k=0;k<c.Count;k++) { try { node.contour.push({len:c.Objects[k].ObjLength()}); } catch(e) { node.contour.push({len:null}); } } } } catch(e) {}'
            $lines += '  try { var butts = o.Butts; if (butts && butts.Count) { node.butts = []; for (var b=0;b<butts.Count;b++) { try { var bt=butts[b]; node.butts.push({sign:String(bt.Sign), material:String(bt.Material), thickness:bt.Thickness, width:bt.Width, elem:bt.ElemIndex}); } catch(e) {} } } } catch(e) {}'
        $lines += '  try { var hs=o.Holes; if(hs && hs.Count){ node.holes=[]; for(var hh=0;hh<hs.Count;hh++){ try{node.holes.push({d:hs.Holes[hh].Diameter, depth:hs.Holes[hh].Depth});}catch(e){} } } } catch(e) {}'
        $lines += '  try { var cs=o.Cuts; if(cs && cs.Count){ node.cuts=cs.Count; } } catch(e) {}'
            $lines += '  result.objects.push(node);'
            $lines += '  var n = 0; try { n = o.Count || 0; } catch(e) {}'
            $lines += '  if (depth < 12) { for (var i=0;i<n;i++) { try { walkNode(o.Objects[i], path+"."+i, depth+1); } catch(e) {} } }'
            $lines += '}'
            $lines += 'walkNode(Model, "model", 0);'
        }
    }
    elseif ($operation -eq 'load') {
        $path = [string]$job.path
        if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
        $path = Get-AsciiPath $path
        $lines += 'LoadModel("' + $path.Replace('\','/') + '"); result.loaded = true;'
    }
    elseif ($operation -eq 'batch_load') {
        $lines += 'result.batches = [];'
        foreach ($pathValue in @($job.models)) {
            $path = [string]$pathValue
            if (-not (Test-AllowedPath $path)) { throw "path not allowed: $path" }
            $lines += 'LoadModel("' + $path.Replace('\','/') + '");'
            $lines += 'var batchPanels = []; Model.forEachPanel(function(p) { batchPanels.push({name:String(p.Name), w:p.ContourWidth, h:p.ContourHeight, t:p.Thickness, material:String(p.MaterialName), gx:p.GabMin.x, gy:p.GabMin.y, gz:p.GabMin.z}); });'
            $lines += 'result.batches.push({path:"' + $path.Replace('\','/') + '", count:batchPanels.length, panels:batchPanels});'
        }
        $lines += 'result.batchCount = result.batches.length;'
    }
    elseif ($operation -eq 'tree') {
        if ($job.path) {
            $treePath = [string]$job.path
            if (-not (Test-AllowedPath $treePath)) { throw "path not allowed: $treePath" }
            $treePath = Get-AsciiPath $treePath
            $lines += 'LoadModel("' + $treePath.Replace('\','/') + '"); result.loaded = true;'
        }
        $lines += 'result.objects = [];'
        $lines += 'function walkNode(o, path, depth) {'
        $lines += '  var node = {path:path, depth:depth, name:"?", type:"?", count:null, thickness:null, material:null};'
        $lines += '  try { node.name = String(o.Name); } catch(e) {}'
        $lines += '  try { node.type = String(o.ElType); } catch(e) {}'
        $lines += '  try { node.thickness = o.Thickness; } catch(e) {}'
        $lines += '  try { node.material = String(o.MaterialName); } catch(e) {}'
        $lines += '  try { node.w = o.ContourWidth; node.h = o.ContourHeight; } catch(e) {}'
        $lines += '  try { var c = o.Contour; if (c && c.Count) { node.contour = []; for (var k=0;k<c.Count;k++) { try { node.contour.push({len:c.Objects[k].ObjLength()}); } catch(e) { node.contour.push({len:null}); } } } } catch(e) {}'
        $lines += '  try { var butts = o.Butts; if (butts && butts.Count) { node.butts = []; for (var b=0;b<butts.Count;b++) { try { var bt=butts[b]; node.butts.push({sign:String(bt.Sign), material:String(bt.Material), thickness:bt.Thickness, width:bt.Width, elem:bt.ElemIndex}); } catch(e) {} } } } catch(e) {}'
        $lines += '  try { var hs=o.Holes; if(hs && hs.Count){ node.holes=[]; for(var hh=0;hh<hs.Count;hh++){ try{node.holes.push({d:hs.Holes[hh].Diameter, depth:hs.Holes[hh].Depth});}catch(e){} } } } catch(e) {}'
        $lines += '  try { var cs=o.Cuts; if(cs && cs.Count){ node.cuts=cs.Count; } } catch(e) {}'
        $lines += '  try { node.gx = o.GabMin.x; node.gy = o.GabMin.y; node.gz = o.GabMin.z; } catch(e) {}'
        $lines += '  result.objects.push(node);'
        $lines += '  var n = 0; try { n = o.Count || 0; } catch(e) {}'
        $lines += '  if (depth < 12) { for (var i=0;i<n;i++) { try { walkNode(o.Objects[i], path+"."+i, depth+1); } catch(e) {} } }'
        $lines += '}'
        $lines += 'walkNode(Model, "model", 0);'
    }
    elseif ($operation -ne 'extract') {
        throw "unsupported operation: $operation"
    }
    $lines += 'Model.forEachPanel(function(p) { result.panels.push({name:String(p.Name), w:p.ContourWidth, h:p.ContourHeight,'
    $lines += ' t:p.Thickness, material:String(p.MaterialName), gx:p.GabMin.x, gy:p.GabMin.y, gz:p.GabMin.z}); });'
    $lines += 'result.modelPanels = result.panels.length; result.status = "success";'
    $lines += '} catch(e) { result.status = "error"; result.error = String(e); }'
    $lines += 'system.writeTextFile(outPath, JSON.stringify(result, null, 2));'
    return ($lines -join "`r`n")
}

Recover-Processing
Write-Log 'gateway v2 started'
while ($true) {
    Set-Status 'idle'
    $jobFile = Get-ChildItem (Join-Path $root 'inbox') -Filter '*.json' -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $jobFile) { Start-Sleep -Seconds 1; continue }
    $id = $jobFile.BaseName
    $processing = Join-Path $root "processing\$id.json"
    try {
        Move-Item $jobFile.FullName $processing -Force
        $job = Get-Content $processing -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($id -notmatch '^[a-f0-9-]{8,64}$') { throw 'invalid job id' }
        $scriptPath = Join-Path $root "scripts\$id.js"
        Build-Script $id $job | Set-Content $scriptPath -Encoding ASCII
        Set-Status 'running' $id
        Write-Log "job $id start"
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exe
        $psi.Arguments = "--eval `"$scriptPath`""
        $psi.UseShellExecute = $false
        $psi.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
        $p = [System.Diagnostics.Process]::Start($psi)
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $resultPath = Join-Path $root "outbox\$id.json"
        while (!(Test-Path $resultPath) -and $timer.Elapsed.TotalSeconds -lt $timeoutSec) {
            Start-Sleep -Milliseconds 250
        }
        if (!(Test-Path $resultPath)) {
            if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
            throw "timeout ${timeoutSec}s"
        }
        if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
        $raw = [IO.File]::ReadAllBytes($resultPath)
        $text = [Text.Encoding]::GetEncoding(1251).GetString($raw)
        $parsed = $text | ConvertFrom-Json
        [IO.File]::WriteAllText($resultPath, ($parsed | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
        if ($parsed.status -ne 'success') { throw ([string]$parsed.error) }
        Remove-Item $processing -Force
        Write-Log "job $id success"
    } catch {
        Write-Log "job $id error: $($_.Exception.Message)"
        Write-ErrorResult $id $_.Exception.Message
        Move-Item $processing (Join-Path $root "errors\$id.json") -Force -ErrorAction SilentlyContinue
    }
}
