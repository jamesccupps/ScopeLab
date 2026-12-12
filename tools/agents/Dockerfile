# ScopeLab agents: Claude Code, Gemini CLI and Antigravity CLI as headless agents with the lab's tools, in a locked
# container (entrypoint.sh: firewall, egress proxy for the model APIs only, unprivileged runner).

# Antigravity CLI: the same steps as Google's installer (antigravity.google/cli/install.sh), pinned to one release and
# its SHA-512 from Google's manifest (.../manifests/linux_amd64.json). To update: read the manifest, change all three.
FROM node:24-slim AS agy
ARG AGY_VERSION=1.5.28
ARG AGY_URL=https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz
ARG AGY_SHA512=011437903a2f6ecd91e7ad84730a8601429ae143efdbd3ffe1878147674bd5d083a692d6af5324dd85bb81806d7e78deacf0b97b2cb24e5a75711699597ebc11
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
 && curl -fsSL -o /tmp/agy.tar.gz "$AGY_URL" \
 && echo "$AGY_SHA512  /tmp/agy.tar.gz" | sha512sum -c - \
 && tar -xzf /tmp/agy.tar.gz -C /tmp antigravity && chmod 755 /tmp/antigravity

FROM node:24-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 iptables iproute2 ca-certificates git jq xxd file binutils \
      procps unzip xz-utils \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g @anthropic-ai/claude-code@2.1.341 @google/gemini-cli@0.73.0 \
 && npm cache clean --force

# Root-owned, so the agent user can't replace it; its self-updater is off (AGY_CLI_DISABLE_AUTO_UPDATE).
COPY --from=agy /tmp/antigravity /usr/local/bin/agy

RUN useradd -m -u 2001 -s /bin/bash agent \
 && useradd -r -u 2002 -M -s /usr/sbin/nologin egress

COPY agents/agentd.py agents/egress_proxy.py agents/entrypoint.sh agents/claude-token.sh agents/agy-login.sh /opt/agents/
RUN sed -i 's/\r$//' /opt/agents/*.py /opt/agents/*.sh && chmod 755 /opt/agents/entrypoint.sh /opt/agents/claude-token.sh /opt/agents/agy-login.sh

ENV DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 AGY_CLI_DISABLE_AUTO_UPDATE=true
EXPOSE 8107
ENTRYPOINT ["/opt/agents/entrypoint.sh"]
