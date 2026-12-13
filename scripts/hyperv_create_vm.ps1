param(
    [switch]$Execute,
    [string]$VmName = 'BAZIS-2022',
    [string]$VmRoot = 'C:\Hyper-V\BAZIS',
    [string]$IsoPath = '',
    [string]$SwitchName = 'Bazis-External',
    [int]$MemoryGB = 8,
    [int]$Cpu = 3,
    [int]$DiskGB = 120
)

$ErrorActionPreference = 'Stop'

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

$proc = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
$drive = (Split-Path -Qualifier $VmRoot) + '\'
$freeGB = [math]::Round((Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($drive.TrimEnd('\'))'").FreeSpace / 1GB, 1)
$admin = Test-Admin
$vt = [bool]$proc.VirtualizationFirmwareEnabled
$hypervisor = (Get-ComputerInfo).HyperVisorPresent
$feature = Get-CimInstance Win32_OptionalFeature -Filter "Name='Microsoft-Hyper-V-All'" | Select-Object -ExpandProperty InstallState
$switches = @(Get-VMSwitch -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)

$report = [ordered]@{
    vm_name = $VmName
    vm_root = $VmRoot
    requested = @{ memory_gb = $MemoryGB; cpu = $Cpu; disk_gb = $DiskGB; iso = $IsoPath; switch = $SwitchName }
    host = @{
        windows = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').ProductName
        build = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').CurrentBuild
        cpu = $proc.Name
        logical = $proc.NumberOfLogicalProcessors
        ram_gb = $ramGB
        admin = $admin
        vt_enabled = $vt
        hypervisor = $hypervisor
        hyperv_feature_state = $feature
        free_gb_on_target = $freeGB
        switches = $switches
    }
    warnings = @()
}
if (-not $admin) { $report.warnings += 'нужны права администратора' }
if (-not $vt) { $report.warnings += 'VT-x выключен в прошивке: включить в BIOS и перезагрузить' }
if (-not $hypervisor) { $report.warnings += 'гипервизор не запущен' }
if ($freeGB -lt $DiskGB) { $report.warnings += "на $drive свободно $freeGB ГБ, нужно $DiskGB ГБ" }
if ($MemoryGB -gt ($ramGB - 4)) { $report.warnings += "VM $MemoryGB ГБ при хосте $ramGB ГБ: рекомендуется 8 ГБ" }
if ($Cpu -gt ($proc.NumberOfLogicalProcessors - 1)) { $report.warnings += "vCPU $Cpu при $($proc.NumberOfLogicalProcessors) потоках: рекомендуется 2-3" }
if ($SwitchName -and $SwitchName -notin $switches) { $report.warnings += "switch $SwitchName не найден" }
if ($IsoPath -and -not (Test-Path $IsoPath)) { $report.warnings += "ISO не найден: $IsoPath" }

$report | ConvertTo-Json -Depth 5
if (-not $Execute) {
    Write-Output 'DRY RUN: VM не создавалась. Для создания добавьте -Execute после устранения предупреждений.'
    exit 0
}
if ($report.warnings.Count -gt 0) {
    throw ('Предварительные проверки не пройдены: ' + ($report.warnings -join '; '))
}
if (-not (Test-Path $VmRoot)) { New-Item -ItemType Directory -Path $VmRoot | Out-Null }
$vm = New-VM -Name $VmName -Generation 2 -MemoryStartupBytes ($MemoryGB * 1GB) `
    -NewVHDPath (Join-Path $VmRoot "$VmName.vhdx") -NewVHDSizeBytes ($DiskGB * 1GB) `
    -SwitchName $SwitchName
Set-VMProcessor -VMName $VmName -Count $Cpu
Set-VMMemory -VMName $VmName -DynamicMemoryEnabled $true -MinimumBytes (4GB) -MaximumBytes ($MemoryGB * 1GB)
if ($IsoPath) {
    Add-VMDvdDrive -VMName $VmName -Path $IsoPath
    $dvd = Get-VMDvdDrive -VMName $VmName
    Set-VMFirmware -VMName $VmName -FirstBootDevice $dvd
}
Write-Output "VM $VmName создана. Запуск не выполнялся."
Get-VM -Name $VmName | Select-Object Name,State,Generation,ProcessorCount,MemoryStartup
