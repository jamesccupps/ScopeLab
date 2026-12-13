#!/usr/bin/env bash
# Starts llama.cpp's own server for ScopeLab ("Local (llama.cpp)"), with the models in models.ini.
# Put this file and models.ini next to llama-server. It listens on Docker's address for this computer (docker0), so
# the lab's containers reach it and your network doesn't. Ctrl+C stops it.
set -eu
cd "$(dirname "$0")"
[ -f models.ini ] || { echo "models.ini is missing: copy models.example.ini to models.ini and edit it."; exit 1; }
HOST=$(ip -4 -o addr show docker0 2>/dev/null | awk '{print $4}' | cut -d/ -f1)
exec ./llama-server --models-preset models.ini --models-max 1 --host "${HOST:-127.0.0.1}" --port 8080
