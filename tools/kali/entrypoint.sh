#!/bin/sh
# ScopeLab Kali container start: firewall first (fail closed), then the tool server as 'mcp'.
set -eu

# LAN workers set up before the rename to ScopeLab pass the old SECLAB_* settings: use each for its SCOPELAB_* name
# when that isn't set. (Only names go through eval, never values.)
for name in $(env | sed -n 's/^SECLAB_\([A-Za-z0-9_]*\)=.*/\1/p'); do
    eval "[ -n \"\${SCOPELAB_$name+x}\" ] || export SCOPELAB_$name=\"\$SECLAB_$name\""
done

mkdir -p /run/seclab /var/log/seclab /workspace/evidence /workspace/samples
chown mcp:mcp /var/log/seclab
chmod 700 /var/log/seclab
# The server (mcp) and the tools (runner) both write evidence; the findings store reads it.
chmod 1777 /workspace/evidence /workspace/samples

if ! python3 /opt/seclab/firewall.py --once; then
    echo "ScopeLab: the firewall could not be set; not starting the tools." >&2
    exit 1
fi
python3 /opt/seclab/firewall.py --loop &

exec runuser -u mcp -- /opt/seclab/venv/bin/python /opt/seclab/server.py
