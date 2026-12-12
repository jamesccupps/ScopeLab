<#
.SYNOPSIS
  Creates the ScopeLab sandbox: a Hyper-V VM (Ubuntu 24.04) where samples run for real, isolated from everything.

.DESCRIPTION
  Run it elevated (the installer does, when you tick "Sandbox VM"). It takes 10 to 20 minutes:
    1. makes the SSH keys the console uses (keys\sandbox_ed25519) and the VM's own host key;
    2. downloads Ubuntu's cloud image, checks its SHA-256 and converts it to a 60 GB dynamic disk;
    3. creates the host-only switch "scopelab-sandbox" (this PC 10.250.0.1, the VM 10.250.0.10);
    4. creates the VM and boots it once on Hyper-V's Default Switch, so it can install its tools (INetSim, strace,
       tcpdump, QEMU user mode for ARM/MIPS programs, ...);
    5. moves it to the host-only switch for good (no internet, no LAN) and takes the "clean" checkpoint that every
       reset goes back to.
  The console then finds it by itself (Sandbox chip in chats). Details: docs/sandbox.md.

.PARAMETER VmDir
  Where the VM's disk and files go (default: vm-disks\sandbox in the ScopeLab folder). About 4 GB at first, up to 60 GB.
#>
param([string]$VmDir = '')

. (Join-Path $PSScriptRoot '..\common.ps1')
$name = 'ScopeLab Sandbox'
$switch = 'scopelab-sandbox'
$pcIp = '10.250.0.1'
$vmIp = '10.250.0.10'
if (-not $VmDir) { $VmDir = Join-Path $ScopeLabRoot 'vm-disks\sandbox' }
New-Item -ItemType Directory -Force -Path $VmDir | Out-Null
Start-Transcript -Path (Join-Path $VmDir 'setup.log') -Force | Out-Null
try {
    Write-Step 'Checking Hyper-V and Docker'
    Assert-Admin
    Assert-HyperV
    Assert-Docker
    if (Get-VM -Name $name -ErrorAction SilentlyContinue) {
        throw "A VM named '$name' exists already. To start over, run vms\sandbox\remove.ps1 first."
    }

    Write-Step 'Making SSH keys'
    $key = Join-Path $KeysDir 'sandbox_ed25519'
    New-SshKeyPair -Path $key -Comment 'scopelab-sandbox'
    $hostKey = New-HostKey -Dir $VmDir -Name 'sandbox'
    Set-KnownHost -File (Join-Path $KeysDir 'sandbox_known_hosts') -Address $vmIp -PublicKey $hostKey.Public
    Write-Note "console key: $key"

    Write-Step 'Getting Ubuntu 24.04 (checked against Ubuntu''s SHA-256 list)'
    $vhd = Join-Path $VmDir 'sandbox.vhdx'
    if (Test-Path $vhd) { throw "$vhd exists already: remove it (or the whole folder) first." }
    Get-UbuntuVhdx -WorkDir (Join-Path $ScopeLabRoot 'vm-disks\cache') -Target $vhd -SizeGB 60

    Write-Step 'Writing the first-boot setup (cloud-init)'
    $seed = Join-Path $VmDir 'seed'
    New-Item -ItemType Directory -Force -Path $seed | Out-Null
    $template = Get-Content -Raw (Join-Path $PSScriptRoot 'user-data.template')
    $userData = Expand-Template $template @{
        SSH_KEY          = (Get-Content -Raw "$key.pub").Trim()
        HOST_KEY_PRIVATE = (Indent $hostKey.Private 4)
        HOST_KEY_PUBLIC  = $hostKey.Public
    }
    Write-Utf8NoBom (Join-Path $seed 'user-data') $userData
    Copy-Item (Join-Path $PSScriptRoot 'meta-data'), (Join-Path $PSScriptRoot 'network-config') $seed
    $iso = Join-Path $VmDir 'seed.iso'
    New-SeedIso -SeedDir $seed -Target $iso

    Write-Step "Creating the host-only switch $switch"
    Add-HostOnlySwitch -Name $switch -PcAddress $pcIp

    Write-Step "Creating the VM '$name'"
    New-VM -Name $name -Generation 2 -MemoryStartupBytes 2GB -VHDPath $vhd -SwitchName 'Default Switch' -Path $VmDir | Out-Null
    Set-VMMemory -VMName $name -DynamicMemoryEnabled $true -MinimumBytes 1GB -StartupBytes 2GB -MaximumBytes 4GB
    Set-VMProcessor -VMName $name -Count 2 -RelativeWeight 50
    Set-VMFirmware -VMName $name -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
    Add-VMDvdDrive -VMName $name -Path $iso
    Set-VMFirmware -VMName $name -FirstBootDevice (Get-VMHardDiskDrive -VMName $name)
    Enable-VMIntegrationService -VMName $name -Name 'Guest Service Interface'
    Set-VM -Name $name -AutomaticStartAction Nothing -AutomaticStopAction ShutDown -AutomaticCheckpointsEnabled $false `
        -Notes 'ScopeLab sandbox for running samples. Isolated switch only after setup. Reset: vms\sandbox\revert.ps1.'

    Write-Step 'First boot: installing its tools (10 to 15 minutes; it switches itself off when done)'
    # On the Default Switch it can reach Ubuntu's package mirrors. When its first-boot setup is done it powers off
    # (power_state in user-data), so nothing here needs to know its temporary address.
    Start-VM -Name $name
    $deadline = (Get-Date).AddMinutes(40)
    while ((Get-VM -Name $name).State -ne 'Off' -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 15
        Write-Host '.' -NoNewline
    }
    Write-Host ''
    if ((Get-VM -Name $name).State -ne 'Off') {
        throw "the VM's first-boot setup didn't finish in 40 minutes (Hyper-V Manager > '$name' > Connect shows what it's doing)"
    }

    Write-Step 'Isolating it (host-only switch, no internet) and taking the clean checkpoint'
    Get-VMNetworkAdapter -VMName $name | Connect-VMNetworkAdapter -SwitchName $switch
    Get-VMDvdDrive -VMName $name | Remove-VMDvdDrive
    Start-VM -Name $name
    $known = Join-Path $KeysDir 'sandbox_known_hosts'
    if (-not (Wait-Ssh -Address $vmIp -Key $key -KnownHosts $known -Check 'test -f /etc/seclab-ready' -Minutes 5)) {
        throw "the VM doesn't answer on $vmIp after the move to $switch, or its setup didn't finish (connect in Hyper-V Manager and run: cloud-init status --long)"
    }
    Write-Note 'tools installed'
    Stop-VM -Name $name -Force
    Checkpoint-VM -Name $name -SnapshotName 'clean'
    Start-VM -Name $name
    # The seed held the VM's private host key; it isn't needed any more.
    Remove-Item -Recurse -Force $seed, $iso, $hostKey.Path, "$($hostKey.Path).pub"

    Write-Step 'Done'
    Write-Note "The sandbox is ready at $vmIp. Chats use it through the Sandbox chip; the console finds it by itself."
    Write-Note 'Reset it to the clean checkpoint any time: vms\sandbox\revert.ps1 (elevated).'
} catch {
    Write-Host ''
    Write-Host "ERROR: $_" -ForegroundColor Red
    Write-Host "Log: $(Join-Path $VmDir 'setup.log')"
    exit 1
} finally {
    Stop-Transcript | Out-Null
}
