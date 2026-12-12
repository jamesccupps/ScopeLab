#!/bin/sh
# Sign Antigravity CLI in with your Google account, once. Run it from a terminal on the PC:
#   docker exec -it -u agent scopelab-agents /opt/agents/agy-login.sh
# Pick the Google sign-in, open the link it prints in your browser, sign in, paste the code back. Then, if you like,
# /config to turn telemetry off (kept with your account), and /quit. The sign-in is kept in the agents-home volume.
# Internet goes through the lab's proxy (model API hosts only).
export HOME=/home/agent HTTPS_PROXY=http://127.0.0.1:3128 HTTP_PROXY=http://127.0.0.1:3128 \
       https_proxy=http://127.0.0.1:3128 http_proxy=http://127.0.0.1:3128 NO_PROXY=localhost,127.0.0.1 \
       no_proxy=localhost,127.0.0.1 AGY_CLI_DISABLE_AUTO_UPDATE=true
cd /home/agent && exec agy
