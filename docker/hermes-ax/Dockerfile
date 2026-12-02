# syntax=docker/dockerfile:1
#
# Hermes AX — immutable, non-root OCI image packaging the `hermes-agent` CLI.
#
# The image is architecture-neutral (linux/amd64, linux/arm64) so the exact same
# artifact runs on local x86_64 homelab nodes (`beehive` / `chunkito`) and GKE
# Axion Arm64 (`c4a`) ComputeClass nodes. See docs/architecture/02-*.md.
#
# Security contract (Spec 02): the runtime image MUST NOT carry API keys, bearer
# tokens, or credentials of any kind — all outbound LLM/Git calls are injected by
# `atenet-egress` outside the actor's kernel boundary. The image ships only the CLI,
# git, ripgrep and curl; no secrets are baked in.
#
# Build (from repo root):
#   docker build -f docker/hermes-ax/Dockerfile -t hermes-ax:latest .
# Or use scripts/build_push_local.sh to target the Spec 01 local registry.

# ---------------------------------------------------------------------------
# Stage 1: builder — install `hermes-agent` into an isolated venv.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ARG HERMES_VERSION=0.0.0
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/hermes-venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# git + ripgrep are needed at build time only for the package metadata/editable
# install; curl is a runtime dependency copied through below.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        ripgrep \
    && rm -rf /var/lib/apt/lists/*

# Install the hermes-agent CLI into a dedicated venv so the runtime layer stays
# hermetic (no pip, no build toolchain) and deterministic.
RUN python3 -m venv /opt/hermes-venv \
    && /opt/hermes-venv/bin/pip install --upgrade pip \
    && if [ "${HERMES_VERSION}" = "0.0.0" ]; then \
        /opt/hermes-venv/bin/pip install hermes-agent; \
       else \
        /opt/hermes-venv/bin/pip install "hermes-agent==${HERMES_VERSION}"; \
       fi

# ---------------------------------------------------------------------------
# Stage 2: runtime — minimal, non-root image.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ARG HERMES_UID=1000
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    HERMES_HOME=/opt/hermes/data \
    PATH="/opt/hermes-venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# Runtime tooling required by the CLI and agent workflows: git for repo operations,
# ripgrep for fast file search, curl for outbound API calls (egress-proxied).
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        openssh-client \
        ripgrep \
    && rm -rf /var/lib/apt/lists/*

# Copy the sealed venv from the builder stage (architecture-matched by BuildKit).
COPY --from=builder /opt/hermes-venv /opt/hermes-venv

# Create a non-root runtime user with the spec-mandated UID 1000.
RUN groupadd -g "${HERMES_UID}" hermes \
    && useradd -m -u "${HERMES_UID}" -g hermes -s /bin/bash hermes \
    && mkdir -p /workspace /opt/hermes/data \
    && chown -R hermes:hermes /workspace /opt/hermes

# Entrypoint dispatches between oneshot task execution and long-lived actor mode.
COPY --chmod=0755 docker/hermes-ax/entrypoint.sh /usr/local/bin/hermes-ax-entrypoint

USER ${HERMES_UID}:${HERMES_UID}
WORKDIR /workspace

ENTRYPOINT ["/usr/local/bin/hermes-ax-entrypoint"]
CMD []
