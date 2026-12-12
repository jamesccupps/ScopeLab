# Resets the ScopeLab sandbox to its "clean" checkpoint (everything since is thrown away) and starts it. Elevated.
# Each run already starts its sample fresh; reset the whole VM after a sample that did something odd, or now and then.
. (Join-Path $PSScriptRoot '..\common.ps1')
Assert-Admin
Restore-VMCheckpoint -VMName 'ScopeLab Sandbox' -Name 'clean' -Confirm:$false
Start-VM -Name 'ScopeLab Sandbox'
Write-Host "The sandbox is back to its clean checkpoint and running."
