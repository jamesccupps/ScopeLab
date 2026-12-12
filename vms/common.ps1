# Shared helpers for the ScopeLab Hyper-V machines (vms\sandbox and vms\worker). Dot-source it: . "$PSScriptRoot\..\common.ps1"
# Needs: Windows 10/11 Pro, Enterprise or Education with Hyper-V, an elevated PowerShell, Docker Desktop running (a
# throwaway container converts the Ubuntu image and makes the first-boot ISO), and the OpenSSH client (built in).

$ErrorActionPreference = 'Stop'
$ScopeLabRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$KeysDir = Join-Path $ScopeLabRoot 'keys'

function Invoke-Quiet([scriptblock]$QuietCommand) {
    # Runs a program, throws away what it prints and returns its exit code. Windows PowerShell 5.1 makes anything a
    # program writes to stderr a fatal error once that's redirected while $ErrorActionPreference is Stop, and still
    # shows it in red under Continue: SilentlyContinue is the only quiet setting.
    $quietEap = $ErrorActionPreference; $ErrorActionPreference = 'SilentlyContinue'
    try { & $QuietCommand *> $null; $LASTEXITCODE } finally { $ErrorActionPreference = $quietEap }
}

# Ubuntu 24.04 LTS cloud image, checked against Ubuntu's published SHA-256 list before use.
$UbuntuRelease = 'https://cloud-images.ubuntu.com/releases/24.04/release'
$UbuntuImage = 'ubuntu-24.04-server-cloudimg-amd64.img'

function Write-Step([string]$Text) { Write-Host ''; Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Note([string]$Text) { Write-Host "    $Text" }

function Assert-Admin {
    $id = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $id.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Run this from an elevated PowerShell (right-click > Run as administrator): Hyper-V needs it.'
    }
}

function Assert-HyperV {
    if (-not (Get-Command Get-VM -ErrorAction SilentlyContinue)) {
        throw ("Hyper-V isn't turned on. Turn it on (needs Windows Pro, Enterprise or Education), restart, and run this again:`n" +
               "  Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All")
    }
    if (-not (Get-VMSwitch -Name 'Default Switch' -ErrorAction SilentlyContinue)) {
        throw "Hyper-V's 'Default Switch' is missing (it gives the VM internet for its first-boot setup)."
    }
}

function Assert-Docker {
    if ((Invoke-Quiet { docker info --format '{{.ServerVersion}}' }) -ne 0) { throw 'Docker Desktop isn''t running. Start it, wait until it says it''s running, and try again.' }
}

function Get-EmptyArg {
    # An empty argument for a native program: Windows PowerShell 5.1 drops '' entirely, so it needs '""';
    # PowerShell 7 passes '' as an empty argument (and '""' as two quote characters).
    if ($PSVersionTable.PSVersion.Major -ge 7) { return '' } else { return '""' }
}

function Protect-KeyFile([string]$Path) {
    # Windows' ssh refuses a private key that other accounts can read, and a folder like C:\ScopeLab (or a whole
    # drive) lets them by default: only you, SYSTEM and Administrators (by SID, so it works in every Windows language).
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & icacls.exe $Path /inheritance:r /grant:r "*${me}:(F)" '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "couldn't restrict who can read $Path (icacls exit $LASTEXITCODE)" }
}

function New-SshKeyPair([string]$Path, [string]$Comment) {
    # An ed25519 key pair without a passphrase (the console uses it unattended). Kept if it exists.
    if (Test-Path $Path) { Protect-KeyFile $Path; Write-Note "using the existing key $Path"; return }
    New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
    & ssh-keygen.exe -q -t ed25519 -N (Get-EmptyArg) -C $Comment -f $Path
    if (-not (Test-Path $Path)) { throw "ssh-keygen couldn't make $Path (is the OpenSSH client installed?)" }
    Protect-KeyFile $Path
    # Check it really has no passphrase: -y prints the public key only if the empty passphrase opens it.
    if ((Invoke-Quiet { & ssh-keygen.exe -y -P (Get-EmptyArg) -f $Path }) -ne 0) { Remove-Item $Path, "$Path.pub" -Force; throw "the new key $Path came out with a passphrase" }
}

function Get-UbuntuVhdx([string]$WorkDir, [string]$Target, [int]$SizeGB) {
    # Download the Ubuntu cloud image once, check its SHA-256, and convert it to a dynamic VHDX of $SizeGB.
    New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
    $img = Join-Path $WorkDir $UbuntuImage
    # Ubuntu serves the list without a Content-Type, so Windows PowerShell hands back bytes: decode them.
    $raw = (Invoke-WebRequest -UseBasicParsing -Uri "$UbuntuRelease/SHA256SUMS").Content
    $sums = if ($raw -is [byte[]]) { [Text.Encoding]::ASCII.GetString($raw) } else { "$raw" }
    $line = ($sums -split "`r?`n") | Where-Object { $_ -match [regex]::Escape($UbuntuImage) + '$' } | Select-Object -First 1
    if (-not $line) { throw "Ubuntu's SHA256SUMS has no entry for $UbuntuImage" }
    $want = ($line -split '\s+')[0].ToLower()
    if (-not (Test-Path $img) -or (Get-FileHash -Algorithm SHA256 $img).Hash.ToLower() -ne $want) {
        Write-Note "downloading $UbuntuImage (about 600 MB)..."
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri "$UbuntuRelease/$UbuntuImage" -OutFile $img
        $ProgressPreference = 'Continue'
    }
    $got = (Get-FileHash -Algorithm SHA256 $img).Hash.ToLower()
    if ($got -ne $want) { Remove-Item $img -Force; throw "the Ubuntu image's SHA-256 doesn't match Ubuntu's list: deleted it, try again" }
    Write-Note "image checked (SHA-256 $($want.Substring(0, 16))...)"

    # qemu-img in a throwaway container; files go in and out with docker cp (no folder of this PC is mounted).
    $c = "scopelab-vmprep-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    docker create --name $c alpine:3 sh -c "apk add --no-cache qemu-img >/dev/null && qemu-img resize -f qcow2 /tmp/in.img ${SizeGB}G >/dev/null && qemu-img convert -f qcow2 -O vhdx -o subformat=dynamic /tmp/in.img /tmp/out.vhdx" | Out-Null
    try {
        docker cp $img "${c}:/tmp/in.img" | Out-Null
        docker start -a $c | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'converting the image failed (docker logs for details)' }
        docker cp "${c}:/tmp/out.vhdx" $Target | Out-Null
    } finally {
        Invoke-Quiet { docker rm -f $c } | Out-Null
    }
    if (-not (Test-Path $Target)) { throw "the converted disk $Target is missing" }
}

function New-SeedIso([string]$SeedDir, [string]$Target) {
    # A cloud-init "NoCloud" ISO (volume label cidata) from the files in $SeedDir.
    $c = "scopelab-vmprep-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    docker create --name $c alpine:3 sh -c "apk add --no-cache xorriso >/dev/null && xorriso -as mkisofs -quiet -output /tmp/seed.iso -volid cidata -joliet -rock /tmp/seed" | Out-Null
    try {
        docker cp $SeedDir "${c}:/tmp/seed" | Out-Null
        docker start -a $c | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'making the seed ISO failed' }
        docker cp "${c}:/tmp/seed.iso" $Target | Out-Null
    } finally {
        Invoke-Quiet { docker rm -f $c } | Out-Null
    }
}

function Expand-Template([string]$Text, [hashtable]$Values) {
    foreach ($k in $Values.Keys) { $Text = $Text.Replace("{{$k}}", $Values[$k]) }
    if ($Text -match '\{\{[A-Z_]+\}\}') { throw "template value missing: $($Matches[0])" }
    return $Text
}

function Write-Utf8NoBom([string]$Path, [string]$Text) {
    # cloud-init wants plain UTF-8 with LF line ends.
    [IO.File]::WriteAllText($Path, ($Text -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
}

function Add-HostOnlySwitch([string]$Name, [string]$PcAddress) {
    # An internal switch: only this PC and the VMs on it. The PC side gets $PcAddress/24.
    if (Get-VMSwitch -Name $Name -ErrorAction SilentlyContinue) { Write-Note "switch $Name exists"; return }
    New-VMSwitch -Name $Name -SwitchType Internal | Out-Null
    Start-Sleep -Seconds 3
    $ifIndex = (Get-NetAdapter -Name "vEthernet ($Name)").ifIndex
    New-NetIPAddress -InterfaceIndex $ifIndex -IPAddress $PcAddress -PrefixLength 24 | Out-Null
    Write-Note "created switch $Name (this PC: $PcAddress/24)"
}

function Wait-Ssh([string]$Address, [string]$Key, [string]$KnownHosts, [string]$Check, [int]$Minutes = 20) {
    # Wait until `ssh analyst@$Address $Check` succeeds (cloud-init writes /etc/seclab-ready when it's done).
    $deadline = (Get-Date).AddMinutes($Minutes)
    while ((Get-Date) -lt $deadline) {
        $code = Invoke-Quiet { & ssh.exe -i $Key -o UserKnownHostsFile="$KnownHosts" -o StrictHostKeyChecking=yes `
            -o ConnectTimeout=5 -o BatchMode=yes "analyst@$Address" $Check }
        if ($code -eq 0) { return $true }
        Start-Sleep -Seconds 15
        Write-Host '.' -NoNewline
    }
    Write-Host ''
    return $false
}

function New-HostKey([string]$Dir, [string]$Name) {
    # The VM's own SSH host key, made here and given to it at first boot: the PC knows it before the first
    # connection, so there's no "trust on first use".
    $path = Join-Path $Dir "${Name}_host_ed25519"
    if (Test-Path $path) { Remove-Item $path, "$path.pub" -Force }
    New-SshKeyPair -Path $path -Comment "$Name host key"
    return @{ Private = (Get-Content -Raw $path).Trim(); Public = (Get-Content -Raw "$path.pub").Trim(); Path = $path }
}

function Set-KnownHost([string]$File, [string]$Address, [string]$PublicKey) {
    $parts = $PublicKey -split '\s+'
    Write-Utf8NoBom $File ("$Address $($parts[0]) $($parts[1])`n")
}

function Indent([string]$Text, [int]$Spaces) {
    $pad = ' ' * $Spaces
    return (($Text -replace "`r`n", "`n").Trim() -split "`n" | ForEach-Object { $pad + $_ }) -join "`n"
}
