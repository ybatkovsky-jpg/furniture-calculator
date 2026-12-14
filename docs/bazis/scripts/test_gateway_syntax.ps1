# Syntax-only gate. Does not launch BAZIS or execute the gateway.
$ErrorActionPreference = 'Stop'
$gateway = Join-Path $PSScriptRoot 'gateway_v2.ps1'
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $gateway, [ref]$tokens, [ref]$parseErrors
)
if ($parseErrors.Count -gt 0) {
    foreach ($err in $parseErrors) {
        Write-Host ("{0}:{1}: {2}" -f $err.Extent.StartLineNumber, $err.Extent.StartColumnNumber, $err.Message)
    }
    exit 1
}
$source = [IO.File]::ReadAllText($gateway)
foreach ($marker in @('(?m)^function Build-Script\b', '(?m)^Recover-Processing\s*$', '(?m)^while \(\$true\) \{', '(?m)^\s+if \(\$operation -eq ''module_resize_plan''\) \{')) {
    if ([regex]::Matches($source, $marker).Count -ne 1) {
        throw "Unexpected number of gateway blocks: $marker"
    }
}
Write-Host 'PASS: gateway PowerShell syntax and single main loop'
exit 0
