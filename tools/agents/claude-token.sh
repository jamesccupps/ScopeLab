#!/bin/sh
# Make a Claude Code sign-in token from your Claude subscription, inside the agents container. Run it from a
# terminal on the PC:
#   docker exec -it -u agent scopelab-agents /opt/agents/claude-token.sh
# Open the link it prints, sign in with your Claude account, paste the code back. Copy the token it prints into the
# console (Models & keys > Agents); the console keeps it encrypted. Internet goes through the lab's proxy.
export HOME=/home/agent HTTPS_PROXY=http://127.0.0.1:3128 HTTP_PROXY=http://127.0.0.1:3128 NODE_USE_ENV_PROXY=1
cd /home/agent && exec claude setup-token
