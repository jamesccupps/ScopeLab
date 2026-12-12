# ScopeLab console: the web app (127.0.0.1:3090) and the findings store's MCP tools (:8102) in one container.
# Build context is tools/.

FROM docker.io/library/node:24-alpine AS ui
WORKDIR /ui
COPY console/ui/package.json console/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY console/ui/ ./
RUN npm run build

FROM docker.io/library/python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir mcp==2.3.0 pyyaml==6.0.4 anthropic==2.20.0 \
 && useradd --system --create-home --shell /usr/sbin/nologin findings \
 && mkdir -p /data \
 && chown findings:findings /data
COPY common/scope.py console/app/*.py console/app/models.json /app/
COPY --from=ui /ui/dist /app/static
RUN sed -i 's/\r$//' /app/*.py

USER findings
WORKDIR /app
ENV SCOPELAB_PORT=8102 SCOPELAB_CONSOLE_PORT=3090 PYTHONUNBUFFERED=1
EXPOSE 8102 3090
CMD ["python", "/app/main.py"]
