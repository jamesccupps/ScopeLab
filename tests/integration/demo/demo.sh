#!/usr/bin/env bash
# Starts the throwaway demo lab for the guide's screenshots and fills it (demo.py): a made-up lab camera, a chat
# surveying it with mock Kali tools, and its findings. Never touches a real lab or network.
#   tests/integration/demo/demo.sh          then open http://127.0.0.1:3091 (passphrase scopelab-test-only-0011)
#   tests/integration/stack.sh --down       to remove it
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
DEMO=1 PARTS_ENV="-e SCOPELAB_LAN_WORKER= -e SCOPELAB_PROFILES= -e SCOPELAB_HOST_DIR=C:\\ScopeLab" bash "$HERE/../stack.sh"
"$PY" "$HERE/demo.py"
