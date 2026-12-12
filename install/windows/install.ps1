<#
.SYNOPSIS
  Installs ScopeLab on Windows 10/11: WSL 2, Docker Desktop and Ollama (through winget, if missing), then builds and
  starts the lab and opens the console. Double-click "Install ScopeLab.cmd" to run it.

.DESCRIPTION
  A window asks what to install (the optional parts and a local model sized to this PC's graphics card), then it
  works through the steps in this window. Windows may need one restart (for WSL or Hyper-V): the installer then
  carries on by itself after you sign in again. Safe to run again: it keeps your settings, keys and data, and only
  adds or rebuilds what's needed. Log: state\install.log.

.PARAMETER Parts
  Skip the window: a comma list of optional parts (agents, ghidra, librechat, sandbox, worker, noollama).
.PARAMETER Model
  With -Parts: a model id from tools\console\app\models.json to download, or "none". Default: this PC's everyday pick.
.PARAMETER Adapter
  With "worker": the network adapter to bridge (default: the one with this PC's default route).
.PARAMETER IotVlan
  With "worker": an optional second VLAN for the worker (e.g. your IoT network).
.PARAMETER Unattended
  With -Parts: no questions or pauses; restarts Windows by itself when needed and carries on after you sign in
  (or automatically, with automatic sign-in).
.PARAMETER AcceptDockerTerms
  With -Parts: you accept Docker's Subscription Service Agreement (needed only if Docker Desktop gets installed).
#>
param(
    [string]$Parts = '',
    [string]$Model = '',
    [string]$Adapter = '',
    [int]$IotVlan = 0,
    [switch]$AcceptDockerTerms,
    [switch]$Resume,
    # No questions and no pauses: restarts Windows by itself when WSL or Hyper-V needs it, and carries on after.
    [switch]$Unattended,
    # For the docs: draw the choices window into this PNG (without showing it) and stop. Installs nothing.
    [string]$PreviewTo = ''
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$State = Join-Path $Root 'state'
New-Item -ItemType Directory -Force -Path $State | Out-Null
$ChoicesFile = Join-Path $State 'install-choices.json'
$Catalog = Get-Content -Raw (Join-Path $Root 'tools\console\app\models.json') | ConvertFrom-Json
$ConsoleUrl = 'http://localhost:3090'
# Checks go to 127.0.0.1: Windows PowerShell tries IPv6 for "localhost" first and waits 2 s before IPv4.
$ProbeUrl = 'http://127.0.0.1:3090'
$DockerExe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
$DockerBin = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin'
$RunOnceKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce'

function Write-Step([string]$Text) { Write-Host ''; Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Note([string]$Text) { Write-Host "    $Text" }
function Write-Warn([string]$Text) { Write-Host "    $Text" -ForegroundColor Yellow }

function Stop-WithError([string]$Text) {
    Write-Host ''
    Write-Host "Install stopped: $Text" -ForegroundColor Red
    Write-Host "Log: $(Join-Path $State 'install.log'). Fix the problem and run Install ScopeLab again: it carries on where it stopped."
    Write-Host ''
    if (-not $Unattended) { Read-Host 'Press Enter to close' }
    exit 1
}

function Test-Command([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

function Invoke-Elevated([string]$Command, [string]$What) {
    # Runs a PowerShell command as administrator (Windows shows its UAC prompt) and waits for it.
    Write-Note "Windows will ask for permission to $What."
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $Command)
    return $p.ExitCode
}

function Set-ResumeAfterRestart([hashtable]$Choices, [string]$Why) {
    $Choices.stage = 'resume'
    [IO.File]::WriteAllText($ChoicesFile, ($Choices | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Resume" + $(if ($Unattended) { ' -Unattended' } else { '' })
    New-Item -Force -Path $RunOnceKey | Out-Null
    Set-ItemProperty -Path $RunOnceKey -Name 'ScopeLab install' -Value $cmd
    Write-Host ''
    Write-Host "$Why" -ForegroundColor Yellow
    Write-Host 'The installer carries on by itself after you sign in again.' -ForegroundColor Yellow
    if ($Unattended) { Write-Host 'Restarting in 15 seconds.'; Start-Sleep -Seconds 15; Restart-Computer -Force; exit 0 }
    $a = Read-Host 'Restart now? (y/N)'
    if ($a -match '^(y|yes)$') { Restart-Computer -Force }
    exit 0
}

function Get-Tier([double]$Gb) {
    $tier = $null
    foreach ($t in $Catalog.tiers) { if ($Gb -ge $t.min_gb) { $tier = $t } }
    return $tier
}

function Get-ModelInfo([string]$Id) { return $Catalog.models.$Id }

# ---------------------------------------------------------------------------------------------------- the window

function Show-Choices($Hw, [bool]$DockerMissing, [bool]$OllamaInstalled) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $tier = Get-Tier $Hw.model_vram_gb

    $form = New-Object Windows.Forms.Form
    $form.Text = 'Install ScopeLab'
    $form.AutoScaleMode = 'Dpi'
    $form.Font = New-Object Drawing.Font('Segoe UI', 9)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.ClientSize = New-Object Drawing.Size(640, 640)

    $pos = @{ y = 14 }  # where the next control goes (a hashtable, so the helpers below can move it)
    function Add-Label([string]$Text, [int]$Height = 20, [string]$Style = '') {
        $l = New-Object Windows.Forms.Label
        $l.Text = $Text; $l.Left = 16; $l.Top = $pos.y; $l.Width = 608; $l.Height = $Height
        if ($Style -eq 'title') { $l.Font = New-Object Drawing.Font('Segoe UI Semibold', 13) }
        if ($Style -eq 'dim') { $l.ForeColor = [Drawing.Color]::DimGray }
        $form.Controls.Add($l); $pos.y += $Height + 2
        return $l
    }
    function Add-Check([string]$Text, [bool]$Checked, [string]$Hint) {
        $c = New-Object Windows.Forms.CheckBox
        $c.Text = $Text; $c.Left = 16; $c.Top = $pos.y; $c.Width = 608; $c.Checked = $Checked
        $form.Controls.Add($c); $pos.y += 22
        if ($Hint) {
            $h = New-Object Windows.Forms.Label
            $h.Text = $Hint; $h.Left = 34; $h.Top = $pos.y; $h.Width = 590; $h.Height = 18; $h.ForeColor = [Drawing.Color]::DimGray
            $form.Controls.Add($h); $pos.y += 22
        }
        return $c
    }

    Add-Label 'Install ScopeLab' 30 'title' | Out-Null
    Add-Label 'Your own security lab: a console where AI models work with Kali tools, a workbench and web search, only against the targets you allow.' 36 | Out-Null
    $gpu = if ($Hw.model_vram_gb -gt 0) { ($Hw.gpus | Where-Object { -not $_.integrated } | Select-Object -First 1).name + " ($($Hw.model_vram_gb) GB)" } else { 'no graphics card for models' }
    Add-Label "This PC: $gpu, $($Hw.ram_gb) GB memory, $($Hw.disk_free_gb) GB free on this drive." 20 'dim' | Out-Null
    $pos.y += 6

    $core = Add-Check 'The lab itself: console, Kali tools, workbench, web search' $true 'Always installed. About 8 GB.'
    $core.Enabled = $false
    $ollamaText = if ($OllamaInstalled) { 'Local models with Ollama (already installed)' } else { 'Local models with Ollama (recommended)' }
    $ollama = Add-Check $ollamaText $true 'Runs AI models on this PC: private, free, no account. The console downloads more on its Models page.'

    $ml = New-Object Windows.Forms.Label
    $ml.Text = 'Download now:'; $ml.Left = 34; $ml.Top = $pos.y + 3; $ml.Width = 100
    $form.Controls.Add($ml)
    $model = New-Object Windows.Forms.ComboBox
    $model.DropDownStyle = 'DropDownList'; $model.Left = 136; $model.Top = $pos.y; $model.Width = 488
    $ids = @()
    foreach ($kind in 'standard', 'unrestricted', 'security') {
        $id = $tier.picks.$kind
        $m = Get-ModelInfo $id
        [void]$model.Items.Add("$($Catalog.kinds.$kind.label): $($m.name) ($([math]::Round($m.size_gb, 1)) GB)")
        $ids += $id
    }
    [void]$model.Items.Add('Nothing now (pick on the console''s Models page later)')
    $ids += 'none'
    $model.SelectedIndex = 0
    $form.Controls.Add($model); $pos.y += 30
    Add-Label "Picked for: $($tier.label). Unrestricted models have their refusals removed by their makers; the lab's scope check still applies to every tool they use." 34 'dim' | Out-Null
    $ollama.Add_CheckedChanged({ $model.Enabled = $ollama.Checked }.GetNewClosure())
    $pos.y += 4

    $agents = Add-Check 'Coding agents: Claude Code, Gemini CLI, Antigravity CLI' $false 'They write and run scripts for the lab in a locked container. You sign in with your own accounts. About 2 GB.'
    $ghidra = Add-Check 'Ghidra decompiler' $false 'Reverse engineering of programs and firmware. About a 5.5 GB download.'
    $libre = Add-Check 'LibreChat' $false 'A second chat app with the same tools. The console''s own chat does everything it does. About 2 GB.'
    $sandbox = Add-Check 'Sandbox VM, for running samples safely (Hyper-V)' $false 'An isolated Linux VM with fake internet that records what a program does. About 5 GB.'
    $worker = Add-Check 'LAN worker VM, for testing devices on your network (Hyper-V)' $false 'Kali tools with their own address on your network (discovery, UDP, call-backs). About 6 GB.'

    $al = New-Object Windows.Forms.Label
    $al.Text = 'Bridge adapter:'; $al.Left = 34; $al.Top = $pos.y + 3; $al.Width = 100
    $form.Controls.Add($al)
    $adapter = New-Object Windows.Forms.ComboBox
    $adapter.DropDownStyle = 'DropDownList'; $adapter.Left = 136; $adapter.Top = $pos.y; $adapter.Width = 300
    $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1
    $nics = Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object Status -eq 'Up'
    foreach ($n in $nics) { [void]$adapter.Items.Add($n.Name) }
    if ($route) { $def = ($nics | Where-Object ifIndex -eq $route.ifIndex | Select-Object -First 1).Name; if ($def) { $adapter.SelectedItem = $def } }
    if ($adapter.SelectedIndex -lt 0 -and $adapter.Items.Count) { $adapter.SelectedIndex = 0 }
    $form.Controls.Add($adapter)
    $vl = New-Object Windows.Forms.Label
    $vl.Text = 'IoT VLAN (optional):'; $vl.Left = 446; $vl.Top = $pos.y + 3; $vl.Width = 120
    $form.Controls.Add($vl)
    $vlan = New-Object Windows.Forms.TextBox
    $vlan.Left = 568; $vlan.Top = $pos.y; $vlan.Width = 56
    $form.Controls.Add($vlan); $pos.y += 28
    Add-Label 'The worker bridges that adapter: this PC''s connection drops for a few seconds once while Windows moves it.' 20 'dim' | Out-Null
    foreach ($c in $al, $adapter, $vl, $vlan) { $c.Enabled = $false }
    $worker.Add_CheckedChanged({ foreach ($c in $al, $adapter, $vl, $vlan) { $c.Enabled = $worker.Checked } }.GetNewClosure())
    if (-not $Hw.hyperv_capable) {
        foreach ($c in $sandbox, $worker) { $c.Enabled = $false; $c.Text += ' - needs Windows Pro, Enterprise or Education' }
    }

    $terms = $null
    if ($DockerMissing) {
        $pos.y += 4
        $terms = Add-Check 'I accept the Docker Subscription Service Agreement (Docker Desktop gets installed)' $false ''
        $link = New-Object Windows.Forms.LinkLabel
        $link.Text = 'Read it (free for personal use, education, open source and small businesses)'
        $link.Left = 34; $link.Top = $pos.y; $link.Width = 590
        $link.Add_LinkClicked({ Start-Process 'https://www.docker.com/legal/docker-subscription-service-agreement/' }.GetNewClosure())
        $form.Controls.Add($link); $pos.y += 24
    }

    $ok = New-Object Windows.Forms.Button
    $ok.Text = 'Install'; $ok.Width = 100; $ok.Height = 30; $ok.Left = 416; $ok.Top = $form.ClientSize.Height - 46
    $ok.DialogResult = 'OK'
    $cancel = New-Object Windows.Forms.Button
    $cancel.Text = 'Cancel'; $cancel.Width = 100; $cancel.Height = 30; $cancel.Left = 524; $cancel.Top = $ok.Top
    $cancel.DialogResult = 'Cancel'
    $form.Controls.Add($ok); $form.Controls.Add($cancel)
    $form.AcceptButton = $ok; $form.CancelButton = $cancel
    if ($terms) {
        $ok.Enabled = $false
        $terms.Add_CheckedChanged({ $ok.Enabled = $terms.Checked }.GetNewClosure())
    }
    if ($pos.y + 56 -gt $form.ClientSize.Height) { $form.ClientSize = New-Object Drawing.Size(640, ($pos.y + 60)); $ok.Top = $pos.y + 14; $cancel.Top = $ok.Top }

    if ($PreviewTo) {
        $form.StartPosition = 'Manual'; $form.Location = New-Object Drawing.Point(-4000, -4000)
        $form.Show(); [Windows.Forms.Application]::DoEvents()
        $bmp = New-Object Drawing.Bitmap($form.Width, $form.Height)
        $form.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $form.Width, $form.Height)))
        $bmp.Save($PreviewTo, [Drawing.Imaging.ImageFormat]::Png); $form.Close()
        return $null
    }
    if ($form.ShowDialog() -ne 'OK') { return $null }
    $v = 0
    if ($worker.Checked -and $vlan.Text.Trim()) {
        if (-not [int]::TryParse($vlan.Text.Trim(), [ref]$v) -or $v -lt 1 -or $v -gt 4094) { [Windows.Forms.MessageBox]::Show('The IoT VLAN must be a number from 1 to 4094 (or empty).') | Out-Null; return Show-Choices $Hw $DockerMissing $OllamaInstalled }
    }
    return @{
        ollama = $ollama.Checked; model = $(if ($ollama.Checked) { $ids[$model.SelectedIndex] } else { 'none' })
        agents = $agents.Checked; ghidra = $ghidra.Checked; librechat = $libre.Checked
        sandbox = $sandbox.Checked; worker = $worker.Checked; adapter = "$($adapter.SelectedItem)"; iot_vlan = $v
        docker_terms = [bool]($terms -and $terms.Checked); stage = 'start'
    }
}

# ------------------------------------------------------------------------------------------------------- steps

function Assert-Windows {
    $os = Get-CimInstance Win32_OperatingSystem
    if (-not [Environment]::Is64BitOperatingSystem) { Stop-WithError 'ScopeLab needs 64-bit Windows.' }
    if ([int]$os.BuildNumber -lt 19044) { Stop-WithError "Windows 10 21H2 (build 19044) or newer is needed; this is build $($os.BuildNumber). Run Windows Update first." }
    $cs = Get-CimInstance Win32_ComputerSystem
    $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
    if (-not $cs.HypervisorPresent -and -not $cpu.VirtualizationFirmwareEnabled) {
        Stop-WithError 'Virtualization is turned off in this PC''s firmware (BIOS/UEFI). Turn on "Intel VT-x" or "AMD SVM" there, then run the installer again. Docker needs it.'
    }
    if (-not (Test-Command winget)) {
        Stop-WithError 'winget is missing. Install "App Installer" from the Microsoft Store (it is free), then run the installer again.'
    }
}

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

function Get-NativeOutput([string]$CommandLine) {
    # What a command prints (stdout and stderr) as text; $LASTEXITCODE stays set. cmd merges the two itself, so Windows
    # PowerShell never sees stderr (it would stop on it, or show it as an error).
    (cmd.exe /d /c "$CommandLine 2>&1" | ForEach-Object { "$_" }) -join "`n"
}

function Install-Wsl([hashtable]$Choices) {
    if ((Invoke-Quiet { wsl.exe --status }) -eq 0) { Write-Note 'WSL 2 is installed'; return }
    Write-Step 'Installing WSL 2 (Docker runs on it)'
    $code = Invoke-Elevated 'wsl.exe --install --no-distribution; exit $LASTEXITCODE' 'install WSL 2'
    if ($code -ne 0) { Stop-WithError "WSL's install failed (exit code $code). Running 'wsl --install --no-distribution' in an administrator terminal shows why." }
    Set-ResumeAfterRestart $Choices 'Windows needs a restart to finish installing WSL 2.'
}

function Install-Docker([hashtable]$Choices) {
    if (Test-Path $DockerExe) { Write-Note 'Docker Desktop is installed' }
    else {
        if (-not $Choices.docker_terms) { Stop-WithError 'Docker Desktop is needed, and installing it needs you to accept Docker''s Subscription Service Agreement in the installer window.' }
        Write-Step 'Installing Docker Desktop (about 600 MB)'
        winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements `
            --override 'install --quiet --accept-license --backend=wsl-2'
        if (-not (Test-Path $DockerExe)) { Stop-WithError 'Docker Desktop didn''t install (winget''s message above says why).' }
        $me = [Security.Principal.WindowsIdentity]::GetCurrent()
        $isAdmin = ([Security.Principal.WindowsPrincipal]$me).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        $group = Get-LocalGroupMember -Group 'docker-users' -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq $me.Name }
        if ($group -and -not $isAdmin) {
            Set-ResumeAfterRestart $Choices 'Docker Desktop added you to its "docker-users" group: Windows needs you to sign out and back in (a restart does it).'
        }
    }
    if ($env:Path -notlike "*$DockerBin*") { $env:Path = "$DockerBin;$env:Path" }
    if ((Invoke-Quiet { docker info --format '{{.ServerVersion}}' }) -eq 0) { Write-Note 'Docker is running'; return }
    Write-Step 'Starting Docker Desktop'
    Start-Process $DockerExe
    $deadline = (Get-Date).AddMinutes(6)
    do {
        Start-Sleep -Seconds 5
        Write-Host '.' -NoNewline
        $out = Get-NativeOutput 'docker info --format {{.ServerVersion}}'
        if ($LASTEXITCODE -eq 0) { Write-Host ''; Write-Note "Docker $out is running"; return }
    } until ((Get-Date) -gt $deadline)
    Write-Host ''
    if ("$out" -match 'denied|permission') {
        Set-ResumeAfterRestart $Choices 'Docker says you aren''t allowed to use it yet: Windows needs you to sign out and back in once.'
    }
    Stop-WithError 'Docker Desktop didn''t start in 6 minutes. Open it from the Start menu, finish anything it asks, wait until it says "Engine running", and run the installer again.'
}

function Install-Ollama {
    $exe = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if ((Test-Command ollama) -or (Test-Path $exe)) { Write-Note 'Ollama is installed' }
    else {
        Write-Step 'Installing Ollama (local models)'
        winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
        if (-not (Test-Path $exe) -and -not (Test-Command ollama)) { Stop-WithError 'Ollama didn''t install (winget''s message above says why).' }
    }
    if (-not (Test-Command ollama) -and (Test-Path $exe)) { $env:Path = "$(Split-Path $exe);$env:Path" }
    for ($i = 0; $i -lt 30; $i++) {
        if (Test-Url 'http://127.0.0.1:11434/api/version') { Write-Note 'Ollama is running'; return }
        if ($i -eq 0) {
            $app = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
            if (Test-Path $app) { Start-Process $app } else { Start-Process ollama -ArgumentList 'serve' -WindowStyle Hidden }
        }
        Start-Sleep -Seconds 2
    }
    Write-Warn 'Ollama didn''t answer yet: start it from the Start menu. The lab works without it (cloud models).'
}

function Set-OllamaContext([int]$Tokens) {
    # Ollama gives models a 4K context window unless told otherwise: too small for the lab's instructions and tools.
    # OLLAMA_CONTEXT_LENGTH (for your account) raises it; a value you set yourself is kept.
    $have = [Environment]::GetEnvironmentVariable('OLLAMA_CONTEXT_LENGTH', 'User')
    if ($have -match '^\d+$') { Write-Note "Ollama's context window is set already ($have tokens)"; return [int]$have }
    [Environment]::SetEnvironmentVariable('OLLAMA_CONTEXT_LENGTH', "$Tokens", 'User')
    $env:OLLAMA_CONTEXT_LENGTH = "$Tokens"
    Write-Note "set Ollama's context window to $Tokens tokens (OLLAMA_CONTEXT_LENGTH, picked for this PC)"
    # Ollama reads it when it starts: restart it if it's running already.
    $running = Get-Process -Name 'ollama app', 'ollama' -ErrorAction SilentlyContinue
    if ($running) {
        $running | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
        $app = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
        if (Test-Path $app) { Start-Process $app }
    }
    return $Tokens
}

function New-Secret([int]$Bytes, [string]$Kind) {
    $b = New-Object byte[] $Bytes
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    if ($Kind -eq 'hex') { return (($b | ForEach-Object { $_.ToString('x2') }) -join '') }
    return [Convert]::ToBase64String($b).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Read-EnvFile([string]$Path) {
    $lines = [Collections.Generic.List[string]]::new()
    if (Test-Path $Path) { foreach ($l in (Get-Content $Path)) { $lines.Add($l) } }
    return $lines
}

function Set-EnvValue($Lines, [string]$Key, [string]$Value, [switch]$OnlyIfEmpty) {
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -match "^$([regex]::Escape($Key))=(.*)$") {
            if ($OnlyIfEmpty -and $Matches[1].Trim()) { return }
            $Lines[$i] = "$Key=$Value"; return
        }
    }
    $Lines.Add("$Key=$Value")
}

function Protect-Secret([string]$Path) {
    # Only you, SYSTEM and Administrators may read it (by SID, so it works in every Windows language): a folder like
    # C:\ScopeLab lets other accounts on this PC read files by default.
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & icacls.exe $Path /inheritance:r /grant:r "*${me}:(F)" '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warn "couldn't restrict who can read $Path (icacls exit $LASTEXITCODE)" }
}

function Write-Config([hashtable]$Choices) {
    Write-Step 'Writing settings and folders'
    $envFile = Join-Path $Root '.env'
    $fresh = -not (Test-Path $envFile)
    if ($fresh) { Copy-Item (Join-Path $Root '.env.example') $envFile }
    $lines = Read-EnvFile $envFile
    foreach ($k in 'SCOPELAB_TOKEN_LIBRECHAT', 'SCOPELAB_TOKEN_CLAUDE', 'SCOPELAB_TOKEN_CONSOLE', 'SCOPELAB_TOKEN_CHAT', 'SCOPELAB_CONSOLE_KEY') {
        Set-EnvValue $lines $k (New-Secret 32 'b64') -OnlyIfEmpty
    }
    Set-EnvValue $lines 'SEARXNG_SECRET' (New-Secret 32 'hex') -OnlyIfEmpty
    Set-EnvValue $lines 'CREDS_KEY' (New-Secret 32 'hex') -OnlyIfEmpty
    Set-EnvValue $lines 'CREDS_IV' (New-Secret 16 'hex') -OnlyIfEmpty
    Set-EnvValue $lines 'JWT_SECRET' (New-Secret 32 'hex') -OnlyIfEmpty
    Set-EnvValue $lines 'JWT_REFRESH_SECRET' (New-Secret 32 'hex') -OnlyIfEmpty
    Set-EnvValue $lines 'MEILI_MASTER_KEY' (New-Secret 24 'hex') -OnlyIfEmpty
    $profiles = @()
    if ($Choices.agents) { $profiles += 'agents' }
    if ($Choices.ghidra) { $profiles += 'ghidra' }
    if ($Choices.librechat) { $profiles += 'librechat' }
    Set-EnvValue $lines 'COMPOSE_PROFILES' ($profiles -join ',')
    if ($Choices.ollama_context) { Set-EnvValue $lines 'SCOPELAB_OLLAMA_CONTEXT' "$($Choices.ollama_context)" }
    Set-EnvValue $lines 'SCOPELAB_HOST_DIR' "'$Root'"
    [IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
    Protect-Secret $envFile
    Write-Note $(if ($fresh) { "made .env with new secrets (keep it private)" } else { 'kept your .env and its secrets' })

    foreach ($d in 'scope', 'keys', 'logs', 'uploads', 'images', 'state', 'workspace\evidence', 'workspace\samples',
                   'workspace\reports', 'workspace\handoff', 'workspace\work') {
        New-Item -ItemType Directory -Force -Path (Join-Path $Root $d) | Out-Null
    }
    $scope = Join-Path $Root 'scope\scope.yaml'
    if (-not (Test-Path $scope)) {
        Copy-Item (Join-Path $Root 'install\scope.example.yaml') $scope
        Write-Note 'made an empty scope (scope\scope.yaml): add your targets on the console''s Targets page'
    }
    $proj = Join-Path $Root 'scope\active_project'
    if (-not (Test-Path $proj)) { [IO.File]::WriteAllText($proj, "default`n") }

    # Claude Code on this PC can use the lab's tools when opened in this folder.
    $mcp = Join-Path $Root '.mcp.json'
    if (-not (Test-Path $mcp)) {
        $tok = (($lines | Where-Object { $_ -match '^SCOPELAB_TOKEN_CLAUDE=' }) -split '=', 2)[1]
        $servers = [ordered]@{}
        foreach ($s in @(@('scopelab-kali', 8101), @('scopelab-findings', 8102), @('scopelab-web', 8103), @('scopelab-ghidra', 8104), @('scopelab-sandbox', 8105))) {
            $servers[$s[0]] = [ordered]@{ type = 'http'; url = "http://127.0.0.1:$($s[1])/mcp"; headers = @{ Authorization = "Bearer $tok" } }
        }
        [IO.File]::WriteAllText($mcp, ((@{ mcpServers = $servers } | ConvertTo-Json -Depth 6)), (New-Object Text.UTF8Encoding $false))
        Protect-Secret $mcp
    }
}

function Invoke-Compose([string[]]$Arguments, [string]$What) {
    Push-Location $Root
    try {
        & docker compose @Arguments
        if ($LASTEXITCODE -ne 0) { Stop-WithError "$What failed (the messages above say why)." }
    } finally { Pop-Location }
}

function Start-Lab([hashtable]$Choices) {
    Write-Step 'Getting the parts made by others (search engine, and what you ticked)'
    Invoke-Compose @('pull', '--ignore-buildable', '--quiet') 'Downloading images'
    Write-Step 'Building the lab (the first time takes 15 to 40 minutes: the Kali tools are big)'
    Invoke-Compose @('build') 'Building'
    if ($Choices.librechat) {
        Write-Note 'writing LibreChat''s settings'
        & docker run --rm -v "${Root}:/lab" scopelab-console:local python /lab/tools/sync_context.py --root /lab
        if ($LASTEXITCODE -ne 0) { Stop-WithError 'Writing librechat.yaml failed.' }
    }
    Write-Step 'Starting it'
    Invoke-Compose @('up', '-d', '--remove-orphans') 'Starting the lab'
    for ($i = 0; $i -lt 60; $i++) {
        if (Test-Url $ProbeUrl) { Write-Note "the console answers at $ConsoleUrl"; return }
        Start-Sleep -Seconds 2
    }
    Stop-WithError "The console didn't answer at $ConsoleUrl (docker compose logs console shows why)."
}

function Get-Model([string]$Id) {
    if (-not $Id -or $Id -eq 'none') { return }
    $m = Get-ModelInfo $Id
    if (-not $m) { Write-Warn "No model '$Id' in the catalog; skipped."; return }
    if (-not (Test-Command ollama)) { Write-Warn 'Ollama isn''t available; download models later on the console''s Models page.'; return }
    Write-Step "Downloading $($m.name) ($([math]::Round($m.size_gb, 1)) GB)"
    & ollama pull $m.ollama
    if ($LASTEXITCODE -ne 0) { Write-Warn 'The download didn''t finish. Try again on the console''s Models page.' }
}

function Install-Vms([hashtable]$Choices) {
    if (-not ($Choices.sandbox -or $Choices.worker)) { return }
    Write-Step 'Hyper-V virtual machines'
    if (-not (Get-Command Get-VM -ErrorAction SilentlyContinue)) {
        $code = Invoke-Elevated 'Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All -NoRestart | Out-Null; exit 0' 'turn on Hyper-V'
        if ($code -ne 0) { Stop-WithError 'Turning on Hyper-V failed.' }
        Set-ResumeAfterRestart $Choices 'Windows needs a restart to finish turning on Hyper-V.'
    }
    $log = Join-Path $State 'vm-setup-exit.txt'
    if ($Choices.sandbox -and -not (Test-Path (Join-Path $Root 'keys\sandbox_known_hosts'))) {
        Write-Note 'setting up the sandbox VM in an administrator window (10 to 20 minutes)'
        $code = Invoke-Elevated "& '$Root\vms\sandbox\setup.ps1'; `$c = `$LASTEXITCODE; if (`$c) { Read-Host 'Press Enter to close' }; exit `$c" 'create the sandbox VM'
        if ($code -ne 0) { Write-Warn 'The sandbox VM setup failed (vm-disks\sandbox\setup.log); the rest of the lab works without it.' }
    }
    if ($Choices.worker -and -not (Test-Path (Join-Path $Root 'keys\worker_known_hosts'))) {
        Write-Note 'setting up the LAN worker VM in an administrator window (about 15 minutes)'
        $vmArgs = "-Yes"
        if ($Choices.adapter) { $vmArgs += " -Adapter '$("$($Choices.adapter)" -replace "'", "''")'" }  # quotes doubled: it goes into a command
        if ($Choices.iot_vlan) { $vmArgs += " -IotVlan $($Choices.iot_vlan)" }
        $code = Invoke-Elevated "& '$Root\vms\worker\setup.ps1' $vmArgs; `$c = `$LASTEXITCODE; if (`$c) { Read-Host 'Press Enter to close' }; exit `$c" 'create the LAN worker VM'
        if ($code -ne 0) { Write-Warn 'The LAN worker setup failed (vm-disks\worker\setup.log); the rest of the lab works without it.' }
    }
    Remove-Item -Force -ErrorAction SilentlyContinue $log
}

function New-Shortcuts {
    Write-Step 'Adding shortcuts'
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath('Desktop')
    [IO.File]::WriteAllText((Join-Path $desktop 'ScopeLab.url'), "[InternetShortcut]`r`nURL=$ConsoleUrl`r`n")
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'ScopeLab'
    New-Item -ItemType Directory -Force -Path $menu | Out-Null
    foreach ($n in 'Start ScopeLab', 'Stop ScopeLab', 'Update ScopeLab', 'Uninstall ScopeLab') {
        $lnk = $shell.CreateShortcut((Join-Path $menu "$n.lnk"))
        $lnk.TargetPath = Join-Path $Root "$n.cmd"
        $lnk.WorkingDirectory = $Root
        $lnk.Save()
    }
    [IO.File]::WriteAllText((Join-Path $menu 'ScopeLab console.url'), "[InternetShortcut]`r`nURL=$ConsoleUrl`r`n")
    $guide = $shell.CreateShortcut((Join-Path $menu 'ScopeLab guide.lnk'))
    $guide.TargetPath = Join-Path $Root 'docs\README.md'
    $guide.Save()
    Write-Note 'desktop: ScopeLab; Start menu: ScopeLab (start, stop, update, uninstall, guide)'
}

# -------------------------------------------------------------------------------------------------------- main

Start-Transcript -Path (Join-Path $State 'install.log') -Append | Out-Null
try {
    Write-Host ''
    Write-Host '  ScopeLab installer' -ForegroundColor Cyan
    Write-Host "  Folder: $Root"
    if ($Root -match '[^\x20-\x7E]' -or $Root -match '[''"`$]' -or $Root.StartsWith('\\')) {
        Stop-WithError 'Move the ScopeLab folder to a plain local path (letters, digits and spaces only, not a network share), e.g. C:\ScopeLab, and run it from there.'
    }
    # Files from a downloaded zip carry Windows' "from the internet" mark: clear it on ScopeLab's own files, so the
    # Start/Stop/Update shortcuts don't each ask first.
    Get-ChildItem -Path $Root -Recurse -File -Include *.ps1, *.cmd -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
    Assert-Windows
    Write-Step 'Looking at this PC'
    $hw = & (Join-Path $PSScriptRoot 'hardware.ps1')
    $gpuText = if ($hw.model_vram_gb -gt 0) { "$($hw.model_vram_gb) GB graphics memory" } else { 'no graphics card for models' }
    Write-Note "$($hw.cpu.name), $($hw.ram_gb) GB memory, $gpuText, $($hw.disk_free_gb) GB free"

    if ($Resume -and (Test-Path $ChoicesFile)) {
        $c = Get-Content -Raw $ChoicesFile | ConvertFrom-Json
        $choices = @{}
        foreach ($p in $c.PSObject.Properties) { $choices[$p.Name] = $p.Value }
        Write-Note 'carrying on with the choices you made before the restart'
    } elseif ($Parts) {
        $list = $Parts.ToLower() -split '[,\s]+'
        $tier = Get-Tier $hw.model_vram_gb
        $choices = @{
            ollama = -not ($list -contains 'noollama'); agents = $list -contains 'agents'; ghidra = $list -contains 'ghidra'
            librechat = $list -contains 'librechat'; sandbox = $list -contains 'sandbox'; worker = $list -contains 'worker'
            adapter = $Adapter; iot_vlan = $IotVlan; docker_terms = [bool]$AcceptDockerTerms; stage = 'start'
            model = $(if ($Model) { $Model } else { $tier.picks.standard })
        }
        if (-not $choices.ollama) { $choices.model = 'none' }
    } else {
        $ollamaInstalled = (Test-Command ollama) -or (Test-Path (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'))
        # The preview shows the window as a new PC sees it (Docker and Ollama not installed yet).
        $choices = Show-Choices $hw ((-not (Test-Path $DockerExe)) -or [bool]$PreviewTo) ($ollamaInstalled -and -not $PreviewTo)
        if ($PreviewTo) { Write-Host "Window drawn to $PreviewTo"; exit 0 }
        if (-not $choices) { Write-Host 'Cancelled: nothing was changed.'; exit 0 }
    }
    [IO.File]::WriteAllText($ChoicesFile, ($choices | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
    if ($hw.disk_free_gb -and $hw.disk_free_gb -lt 30) { Write-Warn "Only $($hw.disk_free_gb) GB free here; the lab needs about 15 to 40 GB with its parts and a model." }

    Write-Step 'Checking what''s needed: WSL 2, Docker Desktop, Ollama'
    Install-Wsl $choices
    Install-Docker $choices
    if ($choices.ollama) {
        $choices.ollama_context = Set-OllamaContext ([int](Get-Tier $hw.model_vram_gb).ollama_context)
        Install-Ollama
    }
    Write-Config $choices
    Start-Lab $choices
    if ($choices.ollama) { Get-Model "$($choices.model)" }
    Install-Vms $choices
    New-Shortcuts
    Remove-ItemProperty -Path $RunOnceKey -Name 'ScopeLab install' -ErrorAction SilentlyContinue

    Write-Host ''
    Write-Host '  ScopeLab is installed and running.' -ForegroundColor Green
    Write-Host ''
    Write-Host "  Console: $ConsoleUrl (desktop shortcut 'ScopeLab')"
    Write-Host '  First steps (the console walks you through them):'
    Write-Host '    1. Choose a passphrase for the console.'
    Write-Host '    2. Models: download local models, or add an API key for a cloud model.'
    Write-Host '    3. Targets: add the devices or networks you own or may test.'
    Write-Host "  Guide: $(Join-Path $Root 'docs\README.md')"
    Write-Host ''
    Start-Process $ConsoleUrl
    if (-not $Unattended) { Read-Host 'Press Enter to close this window' }
} catch {
    Stop-WithError "$_"
} finally {
    Stop-Transcript | Out-Null
}
