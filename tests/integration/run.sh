#!/usr/bin/env bash
# Runs the integration checks, each on a fresh throwaway stack (stack.sh). Builds the test images first unless
# SKIP_BUILD=1. usage: tests/integration/run.sh [check ...]    checks: cutoffs tool_progress workbench build_note
# models helpers parts:full parts:minimal (default: all). PYTHON picks the interpreter (default python3).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PY="${PYTHON:-python3}"
cd "$ROOT" || exit 1
if [ -z "${SKIP_BUILD:-}" ]; then
  echo "building the test images..."
  docker build -q -t scopelab-console:test -f tools/console/Dockerfile tools >/dev/null || exit 1
  docker build -q -t scopelab-workbench:test -f tools/workbench/Dockerfile tools >/dev/null || exit 1
fi
checks="${*:-cutoffs tool_progress workbench build_note models helpers parts:full parts:minimal}"
failed=()
for c in $checks; do
  name="${c%%:*}"; arg=""; [ "$name" != "$c" ] && arg="${c#*:}"
  if [ "$c" = "parts:minimal" ]; then export PARTS_ENV="-e SCOPELAB_LAN_WORKER="; else unset PARTS_ENV; fi
  bash "$HERE/stack.sh" >/dev/null 2>&1 || { echo "=== $c: the stack didn't start"; failed+=("$c"); continue; }
  echo "=== $c"
  out="$(cd "$HERE" && "$PY" "check_$name.py" $arg 2>&1)"
  printf '%s\n' "$out" | grep -E "^(ok|FAIL)|ALL OK|FAILED|FAILS|Traceback|Error:"
  printf '%s\n' "$out" | grep -qE "ALL OK|FAILS: none" || failed+=("$c")
done
bash "$HERE/stack.sh" --down
if [ ${#failed[@]} -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "FAILED: ${failed[*]}"; exit 1; fi
