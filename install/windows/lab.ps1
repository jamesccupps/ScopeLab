<#
.SYNOPSIS
  Start, stop, update or uninstall ScopeLab on Windows. The .cmd files in the ScopeLab folder (and the Start menu's
  ScopeLab folder) run this: Start ScopeLab.cmd, Stop ScopeLab.cmd, Update ScopeLab.cmd, Uninstall ScopeLab.cmd.
.PARAMETER Action
  start | stop | status | update | uninstall
#>
param([Parameter(Mandatory = $true)][ValidateSet('start', 'stop', 'status', 'update', 'uninstall')][string]$Action)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$ConsoleUrl = 'http://localhost:3090'
# Checks go to 127.0.0.1: Windows PowerShell tries IPv6 for "localhost" first and waits 2 s before IPv4.
$ProbeUrl = 'http://127.0.0.1:3090'
$DockerExe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
$DockerBin = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin'
$Repo = 'jamesccupps/ScopeLab'
if ($env:Path -notlike "*$DockerBin*") { $env:Path = "$DockerBin;$env:Path" }

function Write-Step([string]$Text) { Write-Host ''; Write-Host "==> $Text" -ForegroundColor Cyan }
function Pause-End { Write-Host ''; Read-Host 'Press Enter to close' | Out-Null }

function Invoke-Quiet([scriptblock]$QuietCommand) {
    # Runs a program, throws away what it prints and returns its exit code. Windows PowerShell 5.1 makes anything a
    # program writes to stderr a fatal error once that's redirected while $ErrorActionPreference is Stop, and still
    # shows it in red under Continue: SilentlyContinue is the only quiet setting.
    $quietEap = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    try { & $QuietCommand *> $null; $LASTEXITCODE } finally { $ErrorActionPreference = $quietEap }
}

function Test-Url([string]$Url) {
    # True if $Url answers with success. A plain .NET request: a failed Invoke-WebRequest lands in the install log as a
    # "TerminatingError" line even when the failure is expected (waiting for something to start) and caught.
    try {
        $req = [Net.WebRequest]::Create($Url); $req.Timeout = 3000
        $req.GetResponse().Close(); return $true
    } catch { return $false }
}

function Start-Docker {
    if ((Invoke-Quiet { docker info --format '{{.ServerVersion}}' }) -eq 0) { return }
    if (-not (Test-Path $DockerExe)) { throw 'Docker Desktop is missing: run Install ScopeLab.cmd.' }
    Write-Step 'Starting Docker Desktop'
    Start-Process $DockerExe
    for ($i = 0; $i -lt 72; $i++) {
        Start-Sleep -Seconds 5
        if ((Invoke-Quiet { docker info --format '{{.ServerVersion}}' }) -eq 0) { return }
        Write-Host '.' -NoNewline
    }
    throw 'Docker Desktop didn''t start in 6 minutes: open it from the Start menu and look at what it says.'
}

function Invoke-Compose([string[]]$Arguments) {
    Push-Location $Root
    try {
        & docker compose @Arguments
        if ($LASTEXITCODE -ne 0) { throw "docker compose $($Arguments -join ' ') failed" }
    } finally { Pop-Location }
}

function Wait-Console {
    for ($i = 0; $i -lt 60; $i++) {
        if (Test-Url $ProbeUrl) { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Test-Busy {
    # Something running in the lab (a chat, a scan, an agent): don't pull the rug out from under it.
    try {
        $r = Invoke-RestMethod -TimeoutSec 5 "$ProbeUrl/api/busy"
        if ($r.busy) { return ($r.what -join ', ') }
    } catch { }
    return ''
}

try {
    switch ($Action) {
        'start' {
            Start-Docker
            Write-Step 'Starting ScopeLab'
            Invoke-Compose @('up', '-d')
            if (Wait-Console) { Start-Process $ConsoleUrl; Write-Host "Running: $ConsoleUrl" -ForegroundColor Green }
            else { throw "The console didn't answer (docker compose logs console shows why)." }
        }
        'stop' {
            $busy = Test-Busy
            if ($busy) {
                $a = Read-Host "Still working: $busy. Stop anyway? (y/N)"
                if ($a -notmatch '^(y|yes)$') { Write-Host 'Nothing stopped.'; Pause-End; exit 0 }
            }
            Write-Step 'Stopping ScopeLab (your data stays)'
            Invoke-Compose @('stop')
            Write-Host 'Stopped. Start ScopeLab.cmd starts it again. Docker Desktop keeps running; quit it from its tray icon if you like.'
            Pause-End
        }
        'status' {
            Start-Docker
            Invoke-Compose @('ps', '--format', 'table {{.Name}}\t{{.Status}}')
            Pause-End
        }
        'update' {
            Start-Docker
            $busy = Test-Busy
            if ($busy) { throw "Still working: $busy. Wait until it's done (or stop it in the console), then update." }
            Write-Step 'Getting the newest ScopeLab'
            if (Test-Path (Join-Path $Root '.git')) {
                Push-Location $Root
                try { git pull --ff-only; if ($LASTEXITCODE -ne 0) { throw 'git pull failed (local changes? git status shows them)' } } finally { Pop-Location }
            } else {
                $rel = Invoke-RestMethod -UseBasicParsing "https://api.github.com/repos/$Repo/releases/latest"
                $asset = $rel.assets | Where-Object { $_.name -eq 'ScopeLab.zip' } | Select-Object -First 1
                if (-not $asset) { throw "The newest release ($($rel.tag_name)) has no ScopeLab.zip." }
                $have = (Get-Content -ErrorAction SilentlyContinue (Join-Path $Root 'VERSION')) -join ''
                Write-Host "    installed: $have   newest: $($rel.tag_name.TrimStart('v'))"
                $zip = Join-Path $env:TEMP "ScopeLab-$($rel.tag_name).zip"
                $tmp = Join-Path $env:TEMP "ScopeLab-$($rel.tag_name)"
                Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile $zip
                if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
                Expand-Archive -Path $zip -DestinationPath $tmp
                $src = Get-ChildItem $tmp -Directory | Select-Object -First 1
                if (-not $src -or -not (Test-Path (Join-Path $src.FullName 'docker-compose.yml'))) { throw 'The release zip doesn''t look like ScopeLab.' }
                # Program files only: your settings, keys, scope, data and notes are never in a release, and stay.
                & robocopy.exe $src.FullName $Root /E /NFL /NDL /NJH /NJS /NP /XD .git | Out-Null
                if ($LASTEXITCODE -ge 8) { throw "copying the new files failed (robocopy exit $LASTEXITCODE)" }
                Remove-Item -Recurse -Force $tmp, $zip
            }
            Write-Step 'Rebuilding and restarting (keeps your settings and data)'
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'install\windows\install.ps1') -Resume
            if (Test-Path (Join-Path $Root 'keys\worker_known_hosts')) {
                Write-Step 'Updating the LAN worker''s Kali tools'
                & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'vms\worker\update.ps1')
            }
        }
        'uninstall' {
            Add-Type -AssemblyName System.Windows.Forms
            $r = [Windows.Forms.MessageBox]::Show(
                "Remove ScopeLab from this PC?`n`nThis stops and removes its containers and images, its shortcuts and (if you made them) its VMs.",
                'Uninstall ScopeLab', 'YesNo', 'Warning')
            if ($r -ne 'Yes') { exit 0 }
            $data = [Windows.Forms.MessageBox]::Show(
                "Also delete your lab's data?`n`nYes: findings, chats, saved keys, evidence, samples, reports and settings are deleted for good.`nNo: they stay in $Root (and Docker's volumes), so a new install picks them up.",
                'Uninstall ScopeLab', 'YesNo', 'Warning')
            Start-Docker
            Write-Step 'Removing containers and images'
            if ($data -eq 'Yes') { Invoke-Compose @('--profile', '*', 'down', '--rmi', 'local', '--volumes') }
            else { Invoke-Compose @('--profile', '*', 'down', '--rmi', 'local') }
            foreach ($vm in @(@('sandbox', 'sandbox_known_hosts'), @('worker', 'worker_known_hosts'))) {
                if (Test-Path (Join-Path $Root "keys\$($vm[1])")) {
                    Write-Step "Removing the $($vm[0]) VM (an administrator window opens)"
                    Start-Process powershell.exe -Verb RunAs -Wait -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $Root "vms\$($vm[0])\remove.ps1"))
                }
            }
            Write-Step 'Removing shortcuts'
            Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Desktop')) 'ScopeLab.url')
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path ([Environment]::GetFolderPath('Programs')) 'ScopeLab')
            if ($data -eq 'Yes') {
                foreach ($d in '.env', '.mcp.json', 'keys', 'scope', 'workspace', 'state', 'logs', 'uploads', 'images', 'vm-disks', 'librechat.yaml') {
                    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $Root $d)
                }
            }
            Write-Host ''
            Write-Host "ScopeLab is removed. You can delete the folder $Root now." -ForegroundColor Green
            Write-Host 'Docker Desktop, WSL and Ollama stay installed (other programs may use them); remove them in Settings > Apps if you like.'
            Write-Host 'Models you downloaded stay in Ollama: "ollama list" shows them, "ollama rm <name>" deletes one.'
            Pause-End
        }
    }
} catch {
    Write-Host ''
    Write-Host "ERROR: $_" -ForegroundColor Red
    Pause-End
    exit 1
}
