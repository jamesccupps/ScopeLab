#!/usr/bin/env bash
# ScopeLab installer for Linux (Ubuntu 22.04+, Debian 12+; other distributions work when Docker is already installed).
# Installs Docker Engine and its compose plugin if missing (and the NVIDIA Container Toolkit for an NVIDIA card), then
# builds and starts the lab with Ollama in a container, downloads a model sized to this computer, and adds the
# `scopelab` command (start, stop, status, update, uninstall). Safe to run again: it keeps your settings and data.
#
#   ./install.sh                      asks what to install
#   ./install.sh --parts agents,ghidra --model none --yes
#
# Options: --parts <list> (agents, ghidra, librechat, noollama), --model <id from tools/console/app/models.json|none>,
#          --yes (no questions), --resume (the same choices as last time; `scopelab update` uses it).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STATE="$ROOT/state"
mkdir -p "$STATE"
LOG="$STATE/install.log"
CHOICES="$STATE/install-choices.env"
CATALOG="$ROOT/tools/console/app/models.json"
CONSOLE_URL="http://localhost:3090"

PARTS=""; MODEL=""; YES=0; RESUME=0
while [ $# -gt 0 ]; do
  case "$1" in
    --parts) PARTS="$2"; shift 2 ;;
    --model) MODEL="$2"; shift 2 ;;
    --yes|-y) YES=1; shift ;;
    --resume) RESUME=1; YES=1; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (--help lists them)"; exit 2 ;;
  esac
done

step() { printf '\n\033[36m==> %s\033[0m\n' "$1"; }
note() { printf '    %s\n' "$1"; }
warn() { printf '    \033[33m%s\033[0m\n' "$1"; }
die() { printf '\n\033[31mInstall stopped: %s\033[0m\nLog: %s. Fix the problem and run the installer again: it carries on.\n' "$1" "$LOG"; exit 1; }
ask() { [ "$YES" = 1 ] && return 0; read -r -p "    $1 [Y/n] " a; [[ ! "$a" =~ ^[Nn] ]]; }
have() { command -v "$1" >/dev/null 2>&1; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  have sudo || die "sudo is needed to install Docker (or run this as root)."
  SUDO="sudo"
fi

printf '\n  \033[36mScopeLab installer\033[0m\n  Folder: %s\n' "$ROOT"
case "$ROOT" in *[!A-Za-z0-9._/~-]*) die "Move the ScopeLab folder to a path without spaces or special characters (e.g. ~/ScopeLab) and run it from there." ;; esac
[ "$(uname -m)" = x86_64 ] || die "ScopeLab needs a 64-bit x86 computer (the Kali image is amd64); this is $(uname -m)."
have python3 || die "python3 is needed (sudo apt install python3)."

step "Looking at this computer"
bash "$ROOT/install/linux/hardware.sh" "$STATE/hardware.json" >/dev/null
read -r VRAM RAM DISK GPU <<<"$(python3 - "$STATE/hardware.json" <<'PY'
import json, sys
h = json.load(open(sys.argv[1]))
g = next((x["name"] for x in h["gpus"] if not x.get("integrated")), "none")
print(h["model_vram_gb"], h["ram_gb"], h.get("disk_free_gb") or 0, g.replace(" ", "_"))
PY
)"
note "$(echo "$GPU" | tr _ ' ') (${VRAM} GB), ${RAM} GB memory, ${DISK} GB free"
[ "${DISK%.*}" -lt 30 ] 2>/dev/null && warn "Only ${DISK} GB free; the lab needs about 15 to 40 GB with its parts and a model."

# The catalog's picks for this much graphics memory: "standard unrestricted security" model ids and the tier label.
read -r PICK_STD PICK_UNR PICK_SEC OLLAMA_CTX <<<"$(python3 - "$CATALOG" "$VRAM" <<'PY'
import json, sys
c = json.load(open(sys.argv[1])); gb = float(sys.argv[2])
tier = [t for t in c["tiers"] if gb >= t["min_gb"]][-1]
print(tier["picks"]["standard"], tier["picks"]["unrestricted"], tier["picks"]["security"], tier.get("ollama_context", 8192))
PY
)"
model_info() {  # model_info <id> <field>: name (with its size), or the Ollama name
  python3 - "$CATALOG" "$1" "$2" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))["models"][sys.argv[2]]
print(f"{m['name']} ({m['size_gb']:.1f} GB)" if sys.argv[3] == "label" else m["ollama"])
PY
}
model_label() { model_info "$1" label; }
model_tag() { model_info "$1" tag; }

# --- choices ----------------------------------------------------------------------------------------------------
if [ "$RESUME" = 1 ] && [ -f "$CHOICES" ]; then
  # shellcheck disable=SC1090
  . "$CHOICES"
  note "the same choices as last time"
elif [ -n "$PARTS" ] || [ "$YES" = 1 ]; then
  C_OLLAMA=1; C_AGENTS=0; C_GHIDRA=0; C_LIBRECHAT=0
  for p in ${PARTS//,/ }; do
    case "$p" in agents) C_AGENTS=1 ;; ghidra) C_GHIDRA=1 ;; librechat) C_LIBRECHAT=1 ;; noollama) C_OLLAMA=0 ;;
      *) die "unknown part: $p (agents, ghidra, librechat, noollama)" ;; esac
  done
  C_MODEL="${MODEL:-$PICK_STD}"; [ "$C_OLLAMA" = 1 ] || C_MODEL=none
elif have whiptail && [ -t 0 ]; then
  sel=$(whiptail --title "Install ScopeLab" --separate-output --checklist \
    "Your own security lab: AI models with Kali tools, a workbench and web search, only against the targets you allow.\n\nThe lab itself (console, Kali tools, workbench, web search; about 8 GB) is always installed. Space ticks:" 20 78 4 \
    ollama "Local models with Ollama (recommended)" ON \
    agents "Coding agents: Claude Code, Gemini CLI, Antigravity (~2 GB)" OFF \
    ghidra "Ghidra decompiler (~5.5 GB)" OFF \
    librechat "LibreChat, a second chat app (~2 GB)" OFF 3>&1 1>&2 2>&3) || { echo "Cancelled: nothing was changed."; exit 0; }
  C_OLLAMA=0; C_AGENTS=0; C_GHIDRA=0; C_LIBRECHAT=0
  for s in $sel; do case "$s" in ollama) C_OLLAMA=1 ;; agents) C_AGENTS=1 ;; ghidra) C_GHIDRA=1 ;; librechat) C_LIBRECHAT=1 ;; esac; done
  C_MODEL=none
  if [ "$C_OLLAMA" = 1 ]; then
    C_MODEL=$(whiptail --title "A local model to download now" --menu \
      "Picked for ${VRAM} GB of graphics memory. Unrestricted models have their refusals removed by their makers; the lab's scope check still applies to every tool they use." 18 78 4 \
      "$PICK_STD" "Everyday: $(model_label "$PICK_STD")" \
      "$PICK_UNR" "Unrestricted: $(model_label "$PICK_UNR")" \
      "$PICK_SEC" "Security-tuned: $(model_label "$PICK_SEC")" \
      none "Nothing now (pick on the console's Models page)" 3>&1 1>&2 2>&3) || C_MODEL=none
  fi
else
  echo; echo "  The lab itself (console, Kali tools, workbench, web search) is always installed. Optional parts:"
  C_OLLAMA=0; C_AGENTS=0; C_GHIDRA=0; C_LIBRECHAT=0
  ask "Local models with Ollama (recommended)?" && C_OLLAMA=1
  YES_SAVED=$YES; YES=0
  ask "Coding agents (Claude Code, Gemini CLI, Antigravity; ~2 GB)?" && C_AGENTS=1 || true
  ask "Ghidra decompiler (~5.5 GB)?" && C_GHIDRA=1 || true
  ask "LibreChat, a second chat app (~2 GB)?" && C_LIBRECHAT=1 || true
  YES=$YES_SAVED
  C_MODEL=none
  [ "$C_OLLAMA" = 1 ] && ask "Download $(model_label "$PICK_STD") now (picked for ${VRAM} GB)?" && C_MODEL="$PICK_STD"
fi
# From here on everything also goes to the log (not before: whiptail needs the terminal to itself).
exec > >(tee -a "$LOG") 2>&1
cat > "$CHOICES" <<EOF
C_OLLAMA=$C_OLLAMA
C_AGENTS=$C_AGENTS
C_GHIDRA=$C_GHIDRA
C_LIBRECHAT=$C_LIBRECHAT
C_MODEL=$C_MODEL
EOF

# --- Docker -----------------------------------------------------------------------------------------------------
step "Checking Docker"
if ! have docker; then
  have apt-get || die "Docker isn't installed and this isn't a Debian/Ubuntu system: install Docker Engine and its compose plugin (https://docs.docker.com/engine/install/), then run this again."
  ask "Install Docker Engine and its compose plugin from your distribution's packages?" || die "Docker is needed."
  $SUDO apt-get update -q
  if apt-cache show docker-compose-v2 >/dev/null 2>&1; then $SUDO apt-get install -y -q docker.io docker-compose-v2
  else $SUDO apt-get install -y -q docker.io docker-compose; fi
  # buildx: Compose builds with it (without it, it warns and uses the older builder)
  apt-cache show docker-buildx >/dev/null 2>&1 && $SUDO apt-get install -y -q docker-buildx
  $SUDO systemctl enable --now docker
fi
DOCKER="docker"
if ! docker info >/dev/null 2>&1; then
  if $SUDO docker info >/dev/null 2>&1; then
    DOCKER="$SUDO docker"
    if [ -n "$SUDO" ] && ! grep -qw docker <<<"$(id -nG)"; then
      $SUDO usermod -aG docker "$USER"
      note "added you to the docker group (takes effect at your next sign-in; until then ScopeLab uses sudo)"
    fi
  else
    die "Docker is installed but not running (sudo systemctl start docker)."
  fi
fi
$DOCKER compose version >/dev/null 2>&1 || die "Docker's compose plugin is missing (sudo apt install docker-compose-v2, or see docs.docker.com)."
CV=$($DOCKER compose version --short | sed 's/^v//')
python3 -c 'import sys; v=[int(x) for x in sys.argv[1].split(".")[:2]]; sys.exit(0 if v >= [2,20] else 1)' "$CV" \
  || die "Docker Compose $CV is too old (2.20 or newer is needed): update Docker."
note "Docker $($DOCKER version --format '{{.Server.Version}}'), Compose $CV"

GPU_FILE=""
if [ "$C_OLLAMA" = 1 ]; then
  if have nvidia-smi; then
    if ! grep -qi 'nvidia' <<<"$($DOCKER info 2>/dev/null)"; then
      step "Setting up the NVIDIA Container Toolkit (lets Ollama's container use the graphics card)"
      if have apt-get && ask "Add NVIDIA's package source and install nvidia-container-toolkit?"; then
        curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | $SUDO gpg --dearmor --yes -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
        curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
          | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
          | $SUDO tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
        $SUDO apt-get update -q && $SUDO apt-get install -y -q nvidia-container-toolkit
        $SUDO nvidia-ctk runtime configure --runtime=docker && $SUDO systemctl restart docker
      else
        warn "Without it Ollama runs on the processor. Guide: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/"
      fi
    fi
    grep -qi 'nvidia' <<<"$($DOCKER info 2>/dev/null)" && GPU_FILE="docker-compose.nvidia.yml"
  elif [ -e /dev/kfd ]; then
    GPU_FILE="docker-compose.rocm.yml"
  fi
  [ -n "$GPU_FILE" ] && note "Ollama gets the graphics card ($GPU_FILE)"
fi

# --- settings ---------------------------------------------------------------------------------------------------
step "Writing settings and folders"
ENV="$ROOT/.env"
fresh=0
[ -f "$ENV" ] || { cp "$ROOT/.env.example" "$ENV"; fresh=1; }
chmod 600 "$ENV"
set_env() {  # set_env KEY VALUE [only-if-empty]
  python3 - "$ENV" "$1" "$2" "${3:-}" <<'PY'
import re, sys
path, key, value, keep = sys.argv[1:5]
lines = open(path, encoding="utf-8").read().splitlines()
for i, l in enumerate(lines):
    m = re.match(rf"^{re.escape(key)}=(.*)$", l)
    if m:
        if keep and m.group(1).strip():
            break
        lines[i] = f"{key}={value}"
        break
else:
    lines.append(f"{key}={value}")
open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
PY
}
b64() { head -c "$1" /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }
hex() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }
for k in SCOPELAB_TOKEN_LIBRECHAT SCOPELAB_TOKEN_CLAUDE SCOPELAB_TOKEN_CONSOLE SCOPELAB_TOKEN_CHAT SCOPELAB_CONSOLE_KEY; do set_env "$k" "$(b64 32)" keep; done
set_env SEARXNG_SECRET "$(hex 32)" keep; set_env CREDS_KEY "$(hex 32)" keep; set_env CREDS_IV "$(hex 16)" keep
set_env JWT_SECRET "$(hex 32)" keep; set_env JWT_REFRESH_SECRET "$(hex 32)" keep; set_env MEILI_MASTER_KEY "$(hex 24)" keep
profiles=()
[ "$C_OLLAMA" = 1 ] && profiles+=(ollama)
[ "$C_AGENTS" = 1 ] && profiles+=(agents)
[ "$C_GHIDRA" = 1 ] && profiles+=(ghidra)
[ "$C_LIBRECHAT" = 1 ] && profiles+=(librechat)
set_env COMPOSE_PROFILES "$(IFS=,; echo "${profiles[*]:-}")"
set_env SCOPELAB_HOST_DIR "$ROOT"
if [ "$C_OLLAMA" = 1 ]; then
  set_env SCOPELAB_OLLAMA_URL "http://ollama:11434/v1"
  # Ollama gives models a 4K context window unless told: too small for the lab's instructions and tools.
  set_env SCOPELAB_OLLAMA_CONTEXT "$OLLAMA_CTX" keep
fi
if [ -n "$GPU_FILE" ]; then set_env COMPOSE_FILE "docker-compose.yml:$GPU_FILE"; else set_env COMPOSE_FILE "docker-compose.yml"; fi
[ "$fresh" = 1 ] && note "made .env with new secrets (keep it private)" || note "kept your .env and its secrets"
mkdir -p "$ROOT"/{scope,keys,logs,uploads,images,state} "$ROOT"/workspace/{evidence,samples,reports,handoff,work}
if [ ! -f "$ROOT/scope/scope.yaml" ]; then
  cp "$ROOT/install/scope.example.yaml" "$ROOT/scope/scope.yaml"
  note "made an empty scope (scope/scope.yaml): add your targets on the console's Targets page"
fi
[ -f "$ROOT/scope/active_project" ] || echo default > "$ROOT/scope/active_project"
if [ ! -f "$ROOT/.mcp.json" ]; then
  python3 - "$ENV" "$ROOT/.mcp.json" <<'PY'
import json, re, sys
tok = next(l.split("=", 1)[1] for l in open(sys.argv[1]) if l.startswith("SCOPELAB_TOKEN_CLAUDE="))
servers = {n: {"type": "http", "url": f"http://127.0.0.1:{p}/mcp", "headers": {"Authorization": f"Bearer {tok.strip()}"}}
           for n, p in [("scopelab-kali", 8101), ("scopelab-findings", 8102), ("scopelab-web", 8103), ("scopelab-ghidra", 8104), ("scopelab-sandbox", 8105)]}
json.dump({"mcpServers": servers}, open(sys.argv[2], "w"), indent=2)
PY
  chmod 600 "$ROOT/.mcp.json"
fi

# --- build and start --------------------------------------------------------------------------------------------
cd "$ROOT"
step "Getting the parts made by others (search engine, Ollama, and what you picked)"
$DOCKER compose pull --ignore-buildable --quiet || die "Downloading images failed (the messages above say why)."
step "Building the lab (the first time takes 15 to 40 minutes: the Kali tools are big)"
$DOCKER compose build || die "Building failed (the messages above say why)."
if [ "$C_LIBRECHAT" = 1 ]; then python3 "$ROOT/tools/sync_context.py" >/dev/null; fi
step "Starting it"
$DOCKER compose up -d --remove-orphans || die "Starting the lab failed."
for _ in $(seq 1 60); do curl -fs -o /dev/null "$CONSOLE_URL" 2>/dev/null && break; sleep 2; done
curl -fsS -o /dev/null "$CONSOLE_URL" || die "The console didn't answer at $CONSOLE_URL (docker compose logs console shows why)."
note "the console answers at $CONSOLE_URL"

if [ "$C_OLLAMA" = 1 ] && [ "$C_MODEL" != none ]; then
  step "Downloading $(model_label "$C_MODEL")"
  $DOCKER exec scopelab-ollama ollama pull "$(model_tag "$C_MODEL")" || warn "The download didn't finish. Try again on the console's Models page."
fi

# --- the scopelab command and a menu entry ---------------------------------------------------------------------------
step "Adding the scopelab command"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sf "$ROOT/install/linux/lab.sh" "$HOME/.local/bin/scopelab"
chmod +x "$ROOT/install/linux/lab.sh" "$ROOT/install/linux/install.sh" "$ROOT/install/linux/hardware.sh"
cat > "$HOME/.local/share/applications/scopelab.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ScopeLab
Comment=Open the ScopeLab console
Exec=xdg-open $CONSOLE_URL
Icon=security-high
Categories=Network;Security;
EOF
case ":$PATH:" in *":$HOME/.local/bin:"*) note "scopelab start | stop | status | update | uninstall" ;;
  *) note "open a new terminal (or sign in again) and the scopelab command works: start, stop, status, update, uninstall" ;; esac

printf '\n  \033[32mScopeLab is installed and running.\033[0m\n\n'
echo "  Console: $CONSOLE_URL"
echo "  First steps (the console walks you through them):"
echo "    1. Choose a passphrase for the console."
echo "    2. Models: download local models, or add an API key for a cloud model."
echo "    3. Targets: add the devices or networks you own or may test."
echo "  Guide: $ROOT/docs/README.md"
echo
have xdg-open && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && xdg-open "$CONSOLE_URL" >/dev/null 2>&1 || true
