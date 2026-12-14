# Sandbox for real Claude Code evaluation runs.
#
# Claude Code runs with permission prompts disabled during the eval, so it
# runs in this container instead of on your machine. Only the per-run project
# copy is mounted (at /work).
#
# Build from the repository root:
#   docker build -f eval/Dockerfile -t rulec-eval .
FROM node:22-bookworm-slim

ARG CLAUDE_CODE_VERSION=latest

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" pnpm@9 \
 && npm cache clean --force

# rulec itself, so the hooks inside the container can run `rulec hook`
COPY pyproject.toml README.md /opt/rulec/
COPY rulec /opt/rulec/rulec
RUN pip3 install --no-cache-dir --break-system-packages /opt/rulec

# the mounted project is owned by the host user
RUN git config --system --add safe.directory '*'

USER node
WORKDIR /work
