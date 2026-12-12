# Removes the ScopeLab sandbox: the VM, its checkpoints and its host-only switch. Elevated. The VM's files in
# vm-disks\sandbox and the console's key in keys\ are deleted too, after you confirm.
. (Join-Path $PSScriptRoot '..\common.ps1')
Assert-Admin
$name = 'ScopeLab Sandbox'
$answer = Read-Host "Delete the sandbox VM '$name', its disk and its switch? (y/N)"
if ($answer -notmatch '^(y|yes)$') { Write-Host 'Nothing changed.'; exit 0 }
if (Get-VM -Name $name -ErrorAction SilentlyContinue) {
    Stop-VM -Name $name -TurnOff -Force -ErrorAction SilentlyContinue
    $path = (Get-VM -Name $name).Path
    Remove-VM -Name $name -Force
    Write-Host "Removed the VM."
}
if (Get-VMSwitch -Name 'scopelab-sandbox' -ErrorAction SilentlyContinue) { Remove-VMSwitch -Name 'scopelab-sandbox' -Force; Write-Host 'Removed the switch.' }
$dir = Join-Path $ScopeLabRoot 'vm-disks\sandbox'
if (Test-Path $dir) { Remove-Item -Recurse -Force $dir; Write-Host "Deleted $dir." }
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $KeysDir 'sandbox_ed25519'), (Join-Path $KeysDir 'sandbox_ed25519.pub'), (Join-Path $KeysDir 'sandbox_known_hosts')
Write-Host 'Done. Restart the console (docker compose restart console) so it stops offering the sandbox.'
