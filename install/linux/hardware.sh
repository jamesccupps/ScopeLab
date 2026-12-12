#!/usr/bin/env bash
# Finds this computer's graphics card(s), memory, processor and free disk, and writes state/hardware.json for the
# console's Models page (and the installer's model pick). Safe to run any time: it only reads.
# usage: install/linux/hardware.sh [output-file]
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$ROOT/state/hardware.json}"
mkdir -p "$(dirname "$OUT")"

json_str() { python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1" 2>/dev/null || printf '"%s"' "$(printf '%s' "$1" | sed 's/["\\]/\\&/g')"; }

gpus=()
best=0
if command -v nvidia-smi >/dev/null 2>&1; then
  while IFS=, read -r name mem; do
    [ -n "$name" ] || continue
    gb=$(awk -v m="$mem" 'BEGIN { printf "%.1f", m / 1024 }')
    gpus+=("{\"vendor\": \"nvidia\", \"name\": $(json_str "$(echo "$name" | xargs)"), \"vram_gb\": $gb}")
    best=$(awk -v a="$best" -v b="$gb" 'BEGIN { print (b > a) ? b : a }')
  done < <(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>/dev/null)
fi
# AMD (and others with amdgpu): the kernel reports each card's own memory.
for f in /sys/class/drm/card[0-9]*/device/mem_info_vram_total; do
  [ -r "$f" ] || continue
  dev="$(dirname "$f")"
  bytes=$(cat "$f")
  gb=$(awk -v b="$bytes" 'BEGIN { printf "%.1f", b / 1073741824 }')
  name="AMD graphics"
  if command -v lspci >/dev/null 2>&1; then
    slot="$(basename "$(readlink -f "$dev")")"
    name="$(lspci -s "$slot" 2>/dev/null | sed 's/^[^:]*: //' | head -1)"
    [ -n "$name" ] || name="AMD graphics"
  fi
  integrated=false
  awk -v g="$gb" 'BEGIN { exit !(g < 2) }' && integrated=true
  gpus+=("{\"vendor\": \"amd\", \"name\": $(json_str "$name"), \"vram_gb\": $gb, \"integrated\": $integrated}")
  [ "$integrated" = false ] && best=$(awk -v a="$best" -v b="$gb" 'BEGIN { print (b > a) ? b : a }')
done

ram_kb=$(awk '/^MemTotal:/ { print $2 }' /proc/meminfo)
ram_gb=$(awk -v k="$ram_kb" 'BEGIN { printf "%.1f", k / 1048576 }')
cpu_name="$(awk -F': ' '/^model name/ { print $2; exit }' /proc/cpuinfo)"
threads=$(nproc 2>/dev/null || echo 1)
cores=$(lscpu -p=core 2>/dev/null | grep -v '^#' | sort -u | wc -l)
[ "$cores" -gt 0 ] || cores=$threads
free_gb=$(df -P -BG "$ROOT" 2>/dev/null | awk 'NR == 2 { gsub("G", "", $4); print $4 }')
os_name="$( (. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME") || uname -sr)"

gpu_json=$(IFS=,; echo "${gpus[*]:-}")
cat > "$OUT" <<EOF
{
  "detected": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "os": "linux",
  "os_name": $(json_str "$os_name"),
  "cpu": {"name": $(json_str "$cpu_name"), "cores": $cores, "threads": $threads},
  "ram_gb": $ram_gb,
  "gpus": [$gpu_json],
  "model_vram_gb": $best,
  "disk_free_gb": ${free_gb:-null},
  "hyperv_capable": false
}
EOF
cat "$OUT"
