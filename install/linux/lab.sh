#!/usr/bin/env bash
# The `scopelab` command (Linux): start, stop, status, update or uninstall ScopeLab. The installer links it into
# ~/.local/bin/scopelab.
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
CONSOLE_URL="http://localhost:3090"
REPO="jamesccupps/ScopeLab"
cd "$ROOT"

DOCKER="docker"
docker info >/dev/null 2>&1 || DOCKER="sudo docker"

busy() {  # what's still working, if anything (chats, Kali jobs)
  curl -fsS --max-time 5 "$CONSOLE_URL/api/busy" 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(", ".join(d["what"]) if d.get("busy") else "")' 2>/dev/null || true
}

case "${1:-}" in
  start)
    $DOCKER compose up -d
    for _ in $(seq 1 60); do curl -fs -o /dev/null "$CONSOLE_URL" 2>/dev/null && break; sleep 2; done
    echo "Running: $CONSOLE_URL"
    ;;
  stop)
    b="$(busy)"
    if [ -n "$b" ]; then read -r -p "Still working: $b. Stop anyway? [y/N] " a; [[ "$a" =~ ^[Yy] ]] || { echo "Nothing stopped."; exit 0; }; fi
    $DOCKER compose stop
    echo "Stopped (your data stays). scopelab start starts it again."
    ;;
  status)
    $DOCKER compose ps --format 'table {{.Name}}\t{{.Status}}'
    ;;
  update)
    b="$(busy)"
    [ -z "$b" ] || { echo "Still working: $b. Wait until it's done (or stop it in the console), then update."; exit 1; }
    if [ -d .git ]; then
      git pull --ff-only
    else
      tag=$(curl -fsS "https://api.github.com/repos/$REPO/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
      echo "installed: $(cat VERSION 2>/dev/null)   newest: ${tag#v}"
      tmp="$(mktemp -d)"
      curl -fsSL "https://github.com/$REPO/releases/download/$tag/ScopeLab.tar.gz" -o "$tmp/ScopeLab.tar.gz"
      tar -xzf "$tmp/ScopeLab.tar.gz" -C "$tmp"
      src="$(find "$tmp" -mindepth 1 -maxdepth 1 -type d | head -1)"
      [ -f "$src/docker-compose.yml" ] || { echo "The release archive doesn't look like ScopeLab."; exit 1; }
      # Program files only: your settings, keys, scope, data and notes are never in a release, and stay.
      cp -a "$src/." "$ROOT/"
      rm -rf "$tmp"
    fi
    bash "$ROOT/install/linux/install.sh" --resume
    ;;
  uninstall)
    read -r -p "Remove ScopeLab's containers, images and the scopelab command? [y/N] " a
    [[ "$a" =~ ^[Yy] ]] || exit 0
    read -r -p "Also delete your lab's data (findings, chats, saved keys, evidence, downloaded models)? This can't be undone. [y/N] " d
    if [[ "$d" =~ ^[Yy] ]]; then
      $DOCKER compose --profile '*' down --rmi local --volumes
      rm -rf .env .mcp.json keys scope workspace state logs uploads images librechat.yaml
    else
      $DOCKER compose --profile '*' down --rmi local
    fi
    rm -f "$HOME/.local/bin/scopelab" "$HOME/.local/share/applications/scopelab.desktop"
    echo "ScopeLab is removed. You can delete $ROOT now. Docker stays installed (other programs may use it)."
    ;;
  *)
    echo "usage: scopelab start | stop | status | update | uninstall"
    echo "  console: $CONSOLE_URL   folder: $ROOT"
    exit 2
    ;;
esac
