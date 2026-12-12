<#
.SYNOPSIS
  Copies the PC's Kali image (scopelab-kali:local) to the LAN worker and restarts its tools. Run it after a Kali rebuild
  (the installer's update does it for you). Doesn't need to be elevated.
#>
param([switch]$SkipStart)
. (Join-Path $PSScriptRoot '..\common.ps1')
$vmIp = '10.251.0.10'
$key = Join-Path $KeysDir 'worker_ed25519'
$knownHosts = Join-Path $KeysDir 'worker_known_hosts'
$ssh = @('-i', $key, '-o', "UserKnownHostsFile=$knownHosts", '-o', 'StrictHostKeyChecking=yes', '-o', 'BatchMode=yes')
$tar = Join-Path $env:TEMP "scopelab-kali-$PID.tar"
try {
    Write-Step 'Saving the Kali image'
    docker save -o $tar scopelab-kali:local
    if ($LASTEXITCODE -ne 0) { throw 'docker save failed' }
    Write-Step "Copying it to the worker ($([math]::Round((Get-Item $tar).Length / 1GB, 1)) GB)"
    & scp.exe -q @ssh $tar "analyst@${vmIp}:/tmp/scopelab-kali.tar"
    if ($LASTEXITCODE -ne 0) { throw 'scp failed (is the worker running? Hyper-V Manager shows it)' }
    $start = if ($SkipStart) { '' } else { ' && cd ~/seclab && docker compose up -d' }
    # A worker set up before the rename to ScopeLab runs the image under its old name: give the new image that name too.
    $legacy = ' && { grep -q "seclab-kali:local" ~/seclab/compose.yml 2>/dev/null && docker tag scopelab-kali:local seclab-kali:local || true; }'
    & ssh.exe @ssh "analyst@$vmIp" "docker load -q -i /tmp/scopelab-kali.tar; rc=`$?; rm -f /tmp/scopelab-kali.tar; [ `$rc -eq 0 ]$legacy$start && docker image prune -f >/dev/null"
    if ($LASTEXITCODE -ne 0) { throw 'loading the image on the worker failed' }
    Write-Note 'done'
    exit 0
} catch {
    Write-Host "ERROR: $_" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $tar
}
