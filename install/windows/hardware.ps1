<#
.SYNOPSIS
  Finds this PC's graphics card(s), memory, processor and free disk, and writes state\hardware.json for the console's
  Models page (and the installer's model pick). Safe to run any time: it only reads.
#>
param([string]$Out = '')

function Get-ScopeLabHardware {
    $gpus = @()
    # NVIDIA: nvidia-smi knows the real memory size.
    $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    if ($smi) {
        # (SilentlyContinue: Windows PowerShell 5.1 would make an nvidia-smi complaint on stderr a fatal error.)
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
        try { $rows = & $smi.Source --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null }
        finally { $ErrorActionPreference = $eap }
        foreach ($r in $rows) {
            $p = $r -split ',\s*'
            if ($p.Count -ge 2 -and $p[1] -match '^\d+') {
                $gpus += [ordered]@{ vendor = 'nvidia'; name = $p[0].Trim(); vram_gb = [math]::Round([double]$p[1] / 1024, 1) }
            }
        }
    }
    # Everything else (and NVIDIA without nvidia-smi): the display driver's registry entry. Win32_VideoController's
    # AdapterRAM stops at 4 GB, so read HardwareInformation.qwMemorySize instead.
    $class = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    Get-ChildItem $class -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $k = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
        $name = "$($k.DriverDesc)"
        if (-not $name -or $name -match 'Basic Display|Remote|Virtual|Hyper-V|Parsec|Meta Virtual') { return }
        $bytes = $k.'HardwareInformation.qwMemorySize'
        if (-not $bytes) { $bytes = $k.'HardwareInformation.MemorySize' }
        if ($bytes -is [byte[]]) { $bytes = [BitConverter]::ToUInt64(($bytes + (,[byte]0 * 8))[0..7], 0) }
        $vendor = if ($name -match 'NVIDIA|GeForce|RTX|Quadro') { 'nvidia' } elseif ($name -match 'AMD|Radeon') { 'amd' } elseif ($name -match 'Intel|Arc') { 'intel' } else { 'other' }
        if ($vendor -eq 'nvidia' -and ($gpus | Where-Object { $_.vendor -eq 'nvidia' })) { return }  # nvidia-smi had it
        $gb = if ($bytes) { [math]::Round([double]$bytes / 1GB, 1) } else { 0 }
        # Integrated graphics share normal memory; count them as no graphics card for model sizes.
        $integrated = $gb -lt 2 -or ($vendor -eq 'intel' -and $name -notmatch 'Arc') -or ($vendor -eq 'amd' -and $name -match 'Radeon\(TM\) Graphics|Vega \d+ Graphics')
        $gpus += [ordered]@{ vendor = $vendor; name = $name; vram_gb = $gb; integrated = [bool]$integrated }
    }
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    $drive = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path.Substring(0, 1)
    $free = (Get-PSDrive -Name $drive -ErrorAction SilentlyContinue).Free
    $best = ($gpus | Where-Object { -not $_.integrated } | Sort-Object { $_.vram_gb } -Descending | Select-Object -First 1)
    return [ordered]@{
        detected       = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        os             = 'windows'
        os_name        = "$($os.Caption) $($os.Version)"
        cpu            = [ordered]@{ name = "$($cpu.Name)".Trim(); cores = [int]$cpu.NumberOfCores; threads = [int]$cpu.NumberOfLogicalProcessors }
        ram_gb         = [math]::Round([double]$cs.TotalPhysicalMemory / 1GB, 1)
        gpus           = @($gpus)
        model_vram_gb  = if ($best) { $best.vram_gb } else { 0 }
        disk_free_gb   = if ($free) { [math]::Round([double]$free / 1GB, 0) } else { $null }
        hyperv_capable = -not ($os.Caption -match 'Home')
    }
}

$hw = Get-ScopeLabHardware
if (-not $Out) { $Out = Join-Path $PSScriptRoot '..\..\state\hardware.json' }
New-Item -ItemType Directory -Force -Path (Split-Path $Out) | Out-Null
[IO.File]::WriteAllText($Out, ($hw | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
$hw
