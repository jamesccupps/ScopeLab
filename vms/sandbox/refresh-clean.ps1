# Replaces the sandbox's "clean" checkpoint with the VM as it is now: run it after updating the sandbox's tools
# (docs/sandbox.md, "Updating the sandbox"). Elevated. Only when no sample has run since the last reset.
. (Join-Path $PSScriptRoot '..\common.ps1')
Assert-Admin
$name = 'ScopeLab Sandbox'
$answer = Read-Host "Make the sandbox as it is now the new clean state? Only if no sample ran since the last reset (y/N)"
if ($answer -notmatch '^(y|yes)$') { Write-Host 'Nothing changed.'; exit 0 }
Get-VMCheckpoint -VMName $name -Name 'clean' -ErrorAction SilentlyContinue | Remove-VMCheckpoint
Checkpoint-VM -Name $name -SnapshotName 'clean'
Write-Host "Checkpoint 'clean' replaced."
