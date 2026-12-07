# nautilus-compass · one image, three uses (rewritten 2026-12-06)
#
#   · A registry (Glama, Smithery, the MCP Registry) starts the image and talks MCP over stdio — the default command.
#   · Whoever self-hosts starts the HTTP API or the daemon with docker-compose.yml, which overrides the command.
#
# Why it was rewritten: the May version copied only the top-level *.py files, sdk/, tests/ and tools/, while
# pyproject.toml maps the package to eleven more directories (middleware/, storage/, proof/, drift/, recall_pkg/,
# skills_pkg/, judges/, assay/, mcp_durable/, metamemory/, gep/). `pip install` found none of them and the build
# failed (Glama reported it on 2026-12-02). This one copies the repository and lets .dockerignore keep out what the
# image does not need, so a new package directory needs no change here.

# syntax=docker/dockerfile:1

# ---- builder: a virtual environment with the package and its extras ----
FROM python:3.12-slim AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
# The CPU-only build of torch first, from its own index: pulled from PyPI it would bring the CUDA libraries
# (several GB) into an image that only embeds on CPU.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip wheel \
    && /opt/venv/bin/pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && /opt/venv/bin/pip install --no-cache-dir -e '.[http,daemon,e2ee]'

# ---- runtime ----
FROM python:3.12-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    NAUTILUS_COMPASS_REPO=/app
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r compass && useradd -r -g compass -m -d /home/compass compass
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /app /app
# /data is the volume docker-compose mounts; /var/lib/compass is where the HTTP API keeps its database and caches by default
RUN mkdir -p /data /var/lib/compass/poi && chown -R compass:compass /app /data /var/lib/compass /home/compass
USER compass

# MCP over stdio. For the HTTP API:
#   docker run <image> uvicorn compass_http_v09:app --host 0.0.0.0 --port 8765
CMD ["compass-mcp"]
EXPOSE 8765 9876

LABEL org.opencontainers.image.title="nautilus-compass" \
      org.opencontainers.image.description="Cross-agent memory layer with drift detection · MCP + A2A · local-first" \
      org.opencontainers.image.version="3.3.3" \
      org.opencontainers.image.licenses="LicenseRef-Modified-MIT" \
      org.opencontainers.image.source="https://github.com/chunxiaoxx/nautilus-compass"
