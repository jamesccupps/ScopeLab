#!/usr/bin/env bash
# Starts a throwaway ScopeLab for the integration checks: a console (scopelab-console:test on 127.0.0.1:3091, its own
# database) with mock models and services inside it, a workbench with no network and its package proxy. It never
# touches a real lab: its own containers, volumes, network and a temporary workspace (tests/integration/.work).
#   stack.sh           (re)start it          stack.sh --down    remove it
# LLAMACPP_URL points the console's llama.cpp provider at a real server (default: the mock).
# PARTS_ENV overrides the optional parts the console sees (default: agents and Ghidra on, a worker and a sandbox key).
# DEMO=1 starts the screenshot demo instead of the test mocks: demo/mock_kali.py (as Kali) and demo/mock_ollama_demo.py
# (as Ollama), with a made-up camera in scope (tests/integration/demo/demo.sh drives it).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export MSYS_NO_PATHCONV=1
N=scopelab-console-leantest; W=scopelab-workbench-test; P=scopelab-workbench-proxy-test
WB_IMAGE="${WB_IMAGE:-scopelab-workbench:test}"
WORK="$HERE/.work"
hostpath() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

docker rm -f $N $W $P >/dev/null 2>&1
docker volume rm wbtest-sock wbtest-pkgs wbtest-proxy-sock >/dev/null 2>&1
docker network rm wbtest-egress >/dev/null 2>&1
rm -rf "$WORK"
[ "${1:-}" = "--down" ] && exit 0

mkdir -p "$WORK/scope" "$WORK/fakejan" "$WORK/workspace/work"
if [ -n "${DEMO:-}" ]; then
  printf 'targets:\n- target: 192.168.50.20\n  note: lab camera (mine)\n- target: 192.168.50.0/24\n  note: lab VLAN (mine)\n  until: 2027-06-30\nexclude:\n- 192.168.50.1\n' > "$WORK/scope/scope.yaml"
else
  printf 'targets: []\nexclude: []\n' > "$WORK/scope/scope.yaml"
fi
echo default > "$WORK/scope/active_project"
printf '[*]\nfit-ctx = 64000\n\n[mock-local]\nctx-size = 32768\n' > "$WORK/fakejan/router.preset.ini"
chmod -R a+rwX "$WORK"
WORKH="$(hostpath "$WORK")"; ROOTH="$(hostpath "$ROOT")"

docker volume create wbtest-sock >/dev/null
docker network create wbtest-egress >/dev/null
docker run -d --init --name $P --network wbtest-egress --user 65534:65534 --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --memory 256m --pids-limit 64 -v wbtest-proxy-sock:/run/pkgproxy \
  "$WB_IMAGE" python /opt/workbench/pkgproxy.py >/dev/null || exit 1
docker run -d --init --name $W --network none --read-only --tmpfs /tmp:size=1g,mode=1777 \
  --tmpfs /home/run:size=256m,uid=1500,gid=1500,mode=0700 --cap-drop ALL --cap-add SETUID --cap-add SETGID \
  --cap-add CHOWN --cap-add KILL --cap-add DAC_OVERRIDE --cap-add FOWNER --security-opt no-new-privileges:true \
  --memory 2g --cpus 2 --pids-limit 256 \
  -v "$WORKH/workspace/work:/workspace/work" -v wbtest-sock:/run/workbench -v wbtest-pkgs:/opt/pkgs \
  -v wbtest-proxy-sock:/run/pkgproxy:ro "$WB_IMAGE" >/dev/null || exit 1
KEY=$(python3 -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())" 2>/dev/null || py -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())")
# shellcheck disable=SC2086
docker run -d --name $N -p 127.0.0.1:3091:3091 -e SCOPELAB_CONSOLE_PORT=3091 \
  --tmpfs /data:uid=999 -v "$WORKH/workspace:/workspace" -v wbtest-sock:/run/seclab/workbench \
  -v "$WORKH/scope:/etc/seclab" -v "$ROOTH/context:/etc/seclab-context:ro" -v "$WORKH/fakejan:/run/seclab/jan:ro" \
  -e SCOPELAB_CONSOLE_KEY="$KEY" -e SCOPELAB_TOKEN_CONSOLE=x3 -e SCOPELAB_TOKEN_CHAT=x4 -e SCOPELAB_TOKEN_CLAUDE=x2 -e SCOPELAB_TOKEN_LIBRECHAT=x1 \
  -e SCOPELAB_JAN_URL=http://127.0.0.1:1339/v1 -e SCOPELAB_GROQ_URL=http://127.0.0.1:1340/v1 \
  -e SCOPELAB_OLLAMA_URL=http://127.0.0.1:1341/v1 -e SCOPELAB_LLAMACPP_URL=${LLAMACPP_URL:-http://127.0.0.1:1339/v1} -e SCOPELAB_HARDWARE_FILE=/tmp/hw.json \
  -e SCOPELAB_LAN_WORKER=127.0.0.2 -e SCOPELAB_AGENTS_URL=http://127.0.0.1:8107 ${DEMO:+-e SCOPELAB_KALI_URL=http://127.0.0.1:8199} \
  ${PARTS_ENV--e SCOPELAB_PROFILES=agents,ghidra -e SCOPELAB_SANDBOX_KEY=/etc/hostname -e SCOPELAB_HOST_DIR=C:\\ScopeLab-test} \
  scopelab-console:test >/dev/null || exit 1
# like the real folders: made by the agents' user (2001) as 0755
docker exec -u 0 $N sh -c 'mkdir -p /workspace/work/default/agents && chown -R 2001:2001 /workspace/work/default && chmod -R 755 /workspace/work/default'
for f in mock_local.py mock_api.py mock_ollama.py mock_agentd.py; do docker cp "$(hostpath "$HERE/mocks/$f")" $N:/tmp/$f; done
for f in mock_kali.py mock_ollama_demo.py; do docker cp "$(hostpath "$HERE/demo/$f")" $N:/tmp/$f; done
docker cp "$(hostpath "$HERE/fixtures/hardware-12gb.json")" $N:/tmp/hw.json
if [ -n "${DEMO:-}" ]; then mocks="mock_local.py mock_api.py mock_agentd.py mock_kali.py mock_ollama_demo.py"
else mocks="mock_local.py mock_api.py mock_ollama.py mock_agentd.py"; fi
for f in $mocks; do docker exec -d $N python /tmp/$f; done
# (shell redirection, not curl -o /dev/null: path conversion is off here, so Windows' curl can't open /dev/null)
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:3091/ >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:3091/ >/dev/null && echo "console up on http://127.0.0.1:3091"
