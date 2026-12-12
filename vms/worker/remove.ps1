# Removes the ScopeLab LAN worker: the VM and both of its switches, and gives this PC's network adapter back to Windows
# directly (the connection drops for a few seconds). Elevated. Also deletes its disk (vm-disks\worker) and the
# console's key for it, and takes it out of .env, after you confirm.
. (Join-Path $PSScriptRoot '..\common.ps1')
Assert-Admin
$name = 'ScopeLab LAN worker'
$answer = Read-Host "Delete the LAN worker VM, its disk and its two switches? This PC's connection drops for a few seconds (y/N)"
if ($answer -notmatch '^(y|yes)$') { Write-Host 'Nothing changed.'; exit 0 }
if (Get-VM -Name $name -ErrorAction SilentlyContinue) {
    Stop-VM -Name $name -TurnOff -Force -ErrorAction SilentlyContinue
    Remove-VM -Name $name -Force
    Write-Host 'Removed the VM.'
}
foreach ($sw in 'scopelab-lan', 'scopelab-mgmt') {
    if (Get-VMSwitch -Name $sw -ErrorAction SilentlyContinue) { Remove-VMSwitch -Name $sw -Force; Write-Host "Removed switch $sw." }
}
$dir = Join-Path $ScopeLabRoot 'vm-disks\worker'
if (Test-Path $dir) { Remove-Item -Recurse -Force $dir; Write-Host "Deleted $dir." }
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $KeysDir 'worker_ed25519'), (Join-Path $KeysDir 'worker_ed25519.pub'), (Join-Path $KeysDir 'worker_known_hosts')
$envFile = Join-Path $ScopeLabRoot '.env'
if (Test-Path $envFile) {
    $lines = Get-Content $envFile | ForEach-Object { if ($_ -match '^(SCOPELAB_WORKERS|SCOPELAB_LAN_WORKER)=') { ($_ -split '=')[0] + '=' } else { $_ } }
    Write-Utf8NoBom $envFile (($lines -join "`n") + "`n")
    Push-Location $ScopeLabRoot
    try { docker compose up -d } finally { Pop-Location }
}
Start-Sleep -Seconds 5
Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | Format-List InterfaceAlias, IPv4Address
Write-Host 'Done.'
