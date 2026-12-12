<#
.SYNOPSIS
  Creates the ScopeLab LAN worker: a small Hyper-V VM (Ubuntu 24.04) that runs the Kali tools on your network itself.

.DESCRIPTION
  The PC's own Kali container sits behind Docker's network translation: no layer 2, unreliable UDP, and devices can't
  connect back to it. The worker fixes that: it gets its own address on your network, so ARP, mDNS/SSDP discovery,
  UDP device protocols and call-backs work. Same scope check, firewall and audit log as on the PC; the firewall covers
  the whole VM (no internet; DHCP, DNS and the scope only). The console manages it over a private host-only link
  (this PC 10.251.0.1, the worker 10.251.0.10); nothing listens on your network's side.

  Run it elevated (the installer does, when you tick "LAN worker VM"). About 15 minutes. IMPORTANT: it bridges a
  network adapter of this PC to Hyper-V. Windows moves this PC's connection onto "vEthernet (scopelab-lan)" with the
  same settings, and the connection drops for a few seconds while that happens. remove.ps1 undoes it.

.PARAMETER Adapter
  The network adapter to bridge (as Get-NetAdapter names it, e.g. "Ethernet"). Default: the wired adapter that has
  this PC's default route. Wi-Fi works less well for layer-2 testing (most Wi-Fi drivers can't bridge properly).

.PARAMETER IotVlan
  Optional: a VLAN ID for a second network, e.g. an IoT VLAN, if this PC's switch port carries it tagged. The worker
  then also gets an address there (iot0), without a default route or DNS from it.

.PARAMETER VmDir
  Where the VM's disk and files go (default: vm-disks\worker in the ScopeLab folder). About 6 GB.

.PARAMETER Yes
  Don't ask before bridging the adapter (the installer asks in its own window).
#>
param([string]$Adapter = '', [int]$IotVlan = 0, [string]$VmDir = '', [switch]$Yes)

. (Join-Path $PSScriptRoot '..\common.ps1')
$name = 'ScopeLab LAN worker'
$pcIp = '10.251.0.1'
$vmIp = '10.251.0.10'
if (-not $VmDir) { $VmDir = Join-Path $ScopeLabRoot 'vm-disks\worker' }
New-Item -ItemType Directory -Force -Path $VmDir | Out-Null
Start-Transcript -Path (Join-Path $VmDir 'setup.log') -Force | Out-Null

function New-HyperVMac {
    # A random MAC in Hyper-V's own range (00:15:5D), as Hyper-V and netplan want it.
    $b = 1..3 | ForEach-Object { Get-Random -Minimum 0 -Maximum 256 }
    return ('00155D{0:X2}{1:X2}{2:X2}' -f $b[0], $b[1], $b[2])
}
function Format-Mac([string]$m) { return (($m.ToLower() -split '(..)' | Where-Object { $_ }) -join ':') }

try {
    Write-Step 'Checking Hyper-V, Docker and the Kali image'
    Assert-Admin
    Assert-HyperV
    Assert-Docker
    if (Get-VM -Name $name -ErrorAction SilentlyContinue) { throw "A VM named '$name' exists already. To start over, run vms\worker\remove.ps1 first." }
    if ((Invoke-Quiet { docker image inspect scopelab-kali:local }) -ne 0) { throw 'The Kali image (scopelab-kali:local) is missing: install ScopeLab first (it builds it).' }
    $envFile = Join-Path $ScopeLabRoot '.env'
    if (-not (Test-Path $envFile)) { throw "$envFile is missing: install ScopeLab first." }

    Write-Step 'Choosing the network adapter to bridge'
    if (-not (Get-VMSwitch -Name 'scopelab-lan' -ErrorAction SilentlyContinue)) {
        if (-not $Adapter) {
            $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1
            $nic = if ($route) { Get-NetAdapter -InterfaceIndex $route.ifIndex -ErrorAction SilentlyContinue }
            if (-not $nic -or $nic.Virtual) { throw 'Couldn''t tell which adapter connects this PC to your network: run it with -Adapter "<name>" (Get-NetAdapter lists them).' }
            $Adapter = $nic.Name
        }
        $nic = Get-NetAdapter -Name $Adapter
        $wifi = $nic.PhysicalMediaType -match '802\.11|Wireless' -or $nic.InterfaceDescription -match 'Wi-?Fi|Wireless'
        Write-Note "adapter: $($nic.Name) ($($nic.InterfaceDescription))"
        if ($wifi) { Write-Host '    Note: this is Wi-Fi. Bridging Wi-Fi works for most tests, but layer-2 tricks behave differently than on a cable.' -ForegroundColor Yellow }
        if (-not $Yes) {
            Write-Host ''
            Write-Host "    Windows will move this PC's connection on '$($nic.Name)' onto a Hyper-V switch (same address and settings)." -ForegroundColor Yellow
            Write-Host '    The connection drops for a few seconds. Downloads in progress may fail. remove.ps1 puts it back.' -ForegroundColor Yellow
            $answer = Read-Host '    Bridge it now? (y/N)'
            if ($answer -notmatch '^(y|yes)$') { throw 'Stopped: nothing was changed.' }
        }
    }

    Write-Step 'Making SSH keys'
    $key = Join-Path $KeysDir 'worker_ed25519'
    New-SshKeyPair -Path $key -Comment 'scopelab-worker'
    $hostKey = New-HostKey -Dir $VmDir -Name 'worker'
    $knownHosts = Join-Path $KeysDir 'worker_known_hosts'
    Set-KnownHost -File $knownHosts -Address $vmIp -PublicKey $hostKey.Public

    Write-Step 'Getting Ubuntu 24.04 (checked against Ubuntu''s SHA-256 list)'
    $vhd = Join-Path $VmDir 'worker.vhdx'
    if (Test-Path $vhd) { throw "$vhd exists already: remove it (or the whole folder) first." }
    Get-UbuntuVhdx -WorkDir (Join-Path $ScopeLabRoot 'vm-disks\cache') -Target $vhd -SizeGB 40

    Write-Step 'Writing the first-boot setup (cloud-init)'
    $lanMac, $mgmtMac, $iotMac = (New-HyperVMac), (New-HyperVMac), (New-HyperVMac)
    $iotBlock = ''
    if ($IotVlan -gt 0) {
        $iotBlock = @"
  iot0:
    match:
      macaddress: "$(Format-Mac $iotMac)"
    set-name: iot0
    dhcp4: true
    dhcp4-overrides:
      use-routes: false
      use-dns: false
      use-ntp: false
      use-domains: false
    optional: true
"@
    }
    $seed = Join-Path $VmDir 'seed'
    New-Item -ItemType Directory -Force -Path $seed | Out-Null
    Write-Utf8NoBom (Join-Path $seed 'user-data') (Expand-Template (Get-Content -Raw (Join-Path $PSScriptRoot 'user-data.template')) @{
        SSH_KEY          = (Get-Content -Raw "$key.pub").Trim()
        HOST_KEY_PRIVATE = (Indent $hostKey.Private 4)
        HOST_KEY_PUBLIC  = $hostKey.Public
    })
    Write-Utf8NoBom (Join-Path $seed 'network-config') (Expand-Template (Get-Content -Raw (Join-Path $PSScriptRoot 'network-config.template')) @{
        LAN_MAC = (Format-Mac $lanMac); MGMT_MAC = (Format-Mac $mgmtMac); IOT_BLOCK = $iotBlock
    })
    Copy-Item (Join-Path $PSScriptRoot 'meta-data') $seed
    $iso = Join-Path $VmDir 'seed.iso'
    New-SeedIso -SeedDir $seed -Target $iso

    Write-Step 'Creating the switches'
    if (-not (Get-VMSwitch -Name 'scopelab-lan' -ErrorAction SilentlyContinue)) {
        Write-Note "bridging '$Adapter' (the connection drops for a few seconds)..."
        New-VMSwitch -Name 'scopelab-lan' -NetAdapterName $Adapter -AllowManagementOS $true | Out-Null
        Start-Sleep -Seconds 10
    }
    Add-HostOnlySwitch -Name 'scopelab-mgmt' -PcAddress $pcIp

    Write-Step "Creating the VM '$name'"
    New-VM -Name $name -Generation 2 -MemoryStartupBytes 2GB -VHDPath $vhd -SwitchName 'scopelab-lan' -Path $VmDir | Out-Null
    Set-VMNetworkAdapter -VMName $name -StaticMacAddress $lanMac
    Get-VMNetworkAdapter -VMName $name | Rename-VMNetworkAdapter -NewName 'lan'
    Add-VMNetworkAdapter -VMName $name -Name 'mgmt' -SwitchName 'scopelab-mgmt' -StaticMacAddress $mgmtMac
    if ($IotVlan -gt 0) {
        Add-VMNetworkAdapter -VMName $name -Name 'iot' -SwitchName 'scopelab-lan' -StaticMacAddress $iotMac
        Set-VMNetworkAdapterVlan -VMName $name -VMNetworkAdapterName 'iot' -Access -VlanId $IotVlan
    }
    # No MAC spoofing: the worker can't pretend to be other devices.
    Get-VMNetworkAdapter -VMName $name | Set-VMNetworkAdapter -MacAddressSpoofing Off
    Set-VMMemory -VMName $name -DynamicMemoryEnabled $true -MinimumBytes 1GB -StartupBytes 2GB -MaximumBytes 4GB
    Set-VMProcessor -VMName $name -Count 2 -RelativeWeight 50
    Set-VMFirmware -VMName $name -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
    Add-VMDvdDrive -VMName $name -Path $iso
    Set-VMFirmware -VMName $name -FirstBootDevice (Get-VMHardDiskDrive -VMName $name)
    Enable-VMIntegrationService -VMName $name -Name 'Guest Service Interface'
    Set-VM -Name $name -AutomaticStartAction Start -AutomaticStartDelay 60 -AutomaticStopAction ShutDown `
        -AutomaticCheckpointsEnabled $false -Notes 'ScopeLab LAN worker: Kali tools on your network (lan), managed over mgmt only.'

    Write-Step 'First boot: installing Docker (5 to 10 minutes)'
    Start-VM -Name $name
    if (-not (Wait-Ssh -Address $vmIp -Key $key -KnownHosts $knownHosts -Check 'test -f /etc/seclab-ready' -Minutes 25)) {
        throw "the worker's setup didn't finish in time (Hyper-V Manager > '$name' > Connect shows what it's doing)"
    }
    Get-VMDvdDrive -VMName $name | Remove-VMDvdDrive
    Remove-Item -Recurse -Force $seed, $iso, $hostKey.Path, "$($hostKey.Path).pub"

    Write-Step 'Copying the Kali tools to it (about 3 GB)'
    & (Join-Path $PSScriptRoot 'update.ps1') -SkipStart
    if ($LASTEXITCODE -ne 0) { throw 'copying the Kali image failed' }
    $tokens = Get-Content $envFile | Where-Object { $_ -match '^SCOPELAB_TOKEN_(LIBRECHAT|CLAUDE|CONSOLE|CHAT)=' }
    $ifaces = if ($IotVlan -gt 0) { 'lan0,iot0' } else { 'lan0' }
    $tmp = Join-Path $env:TEMP "scopelab-worker-$PID"
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    try {
        Write-Utf8NoBom (Join-Path $tmp 'compose.yml') (Expand-Template (Get-Content -Raw (Join-Path $PSScriptRoot 'compose.template.yml')) @{ LAN_IFACES = $ifaces })
        Write-Utf8NoBom (Join-Path $tmp '.env') (($tokens -join "`n") + "`n")
        & scp.exe -q -i $key -o UserKnownHostsFile="$knownHosts" -o StrictHostKeyChecking=yes (Join-Path $tmp 'compose.yml') (Join-Path $tmp '.env') "analyst@${vmIp}:seclab/"
        if ($LASTEXITCODE -ne 0) { throw 'copying the worker settings failed' }
    } finally {
        Remove-Item -Recurse -Force $tmp
    }
    & ssh.exe -i $key -o UserKnownHostsFile="$knownHosts" -o StrictHostKeyChecking=yes "analyst@$vmIp" 'chmod 600 ~/seclab/.env && cd ~/seclab && docker compose up -d'
    if ($LASTEXITCODE -ne 0) { throw 'starting the Kali tools on the worker failed' }

    Write-Step 'Telling the console about it'
    $lines = Get-Content $envFile | Where-Object { $_ -notmatch '^(SCOPELAB_WORKERS|SCOPELAB_LAN_WORKER)=' }
    $lines += "SCOPELAB_WORKERS=lan=$vmIp", "SCOPELAB_LAN_WORKER=$vmIp"
    Write-Utf8NoBom $envFile (($lines -join "`n") + "`n")
    Push-Location $ScopeLabRoot
    try { docker compose up -d } finally { Pop-Location }

    Write-Step 'Done'
    Write-Note "The worker is on your network (address by DHCP) and managed at $vmIp."
    Write-Note 'In chats it is the "Kali (LAN)" chip. After a Kali rebuild, run vms\worker\update.ps1 to copy it over.'
} catch {
    Write-Host ''
    Write-Host "ERROR: $_" -ForegroundColor Red
    Write-Host "Log: $(Join-Path $VmDir 'setup.log')"
    exit 1
} finally {
    Stop-Transcript | Out-Null
}
