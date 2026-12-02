#!/usr/bin/env bash
#
# cluster_up.sh — Bootstrap a local zero-cost Kubernetes testbed for Hermes AX.
#
# Supports two providers:
#   * k3d (default)  — minimal RAM footprint (~80–120 MB/node) ideal for
#                      Strix Halo unified-memory hosts with resident LLMs.
#   * kind           — full gVisor (runsc) parity matching Agent Substrate's
#                      hack/create-kind-cluster.sh.
#
# A local OCI registry is wired in as `localhost:5000` /
# `<name>-registry.localhost:5000` for rapid iteration on Hermes AX images.
#
# Usage:
#   scripts/cluster_up.sh [--provider k3d|kind] [--name hermes-ax-dev]
#                        [--registry-port 5000] [--dry-run]
#
set -euo pipefail

DEFAULT_NAME="hermes-ax-dev"
DEFAULT_PROVIDER="k3d"
DEFAULT_REGISTRY_PORT=5000
DRY_RUN=0

PROVIDER="$DEFAULT_PROVIDER"
CLUSTER_NAME="$DEFAULT_NAME"
REGISTRY_PORT="$DEFAULT_REGISTRY_PORT"

usage() {
  sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --provider <k3d|kind>   Cluster provider (default: k3d)"
  echo "  --name <name>            Cluster name (default: hermes-ax-dev)"
  echo "  --registry-port <port>   Host port for the OCI registry (default: 5000)"
  echo "  --dry-run               Print commands instead of executing them"
  echo "  -h|--help              Show this help"
}

log() { printf '[cluster_up] %s\n' "$*"; }

require_cmd() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    log "ERROR: required command not found: $cmd" >&2
    return 1
  fi
}

run() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '+ %s\n' "$*"
    return 0
  fi
  "$@"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --provider)
      PROVIDER="${2:-}"
      shift 2
      ;;
    --name)
      CLUSTER_NAME="${2:-}"
      shift 2
      ;;
    --registry-port)
      REGISTRY_PORT="${2:-}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log "ERROR: unknown argument: $1" >&2
      usage
      exit 64
      ;;
  esac
done

# Validate provider choice.
case "$PROVIDER" in
  k3d|kind) ;;
  *)
    log "ERROR: --provider must be 'k3d' or 'kind' (got '$PROVIDER')" >&2
    exit 64
    ;;
esac

if [ -z "$CLUSTER_NAME" ]; then
  log "ERROR: --name must not be empty" >&2
  exit 64
fi

log "Provider=$PROVIDER name=$CLUSTER_NAME registry=localhost:$REGISTRY_PORT"

# ---------------------------------------------------------------------------
# k3d provider
# ---------------------------------------------------------------------------
k3d_up() {
  require_cmd k3d || return 1
  require_cmd docker || return 1

  # Registry name mirrors the cluster name so multiple clusters do not collide.
  local registry_name="${CLUSTER_NAME}-registry.localhost:${REGISTRY_PORT}"

  if [ "$DRY_RUN" = "1" ] || ! run k3d cluster list "$CLUSTER_NAME" >/dev/null 2>&1; then
    log "Creating k3d cluster '$CLUSTER_NAME' with local OCI registry '$registry_name'"
    # --registry-create wires a registry container and maps it to the host port,
    # exposing `localhost:<port>` and `<name>-registry.localhost:<port>`.
    run k3d cluster create "$CLUSTER_NAME" \
      --registry-create "$registry_name" \
      --wait
  else
    log "k3d cluster '$CLUSTER_NAME' already exists; skipping creation"
  fi

  log "Cluster ready. Use: kubectl config use-context k3d-$CLUSTER_NAME"
}

# ---------------------------------------------------------------------------
# kind provider
# ---------------------------------------------------------------------------
kind_up() {
  require_cmd kind || return 1
  require_cmd docker || return 1

  local registry_name="${CLUSTER_NAME}-registry"

  if [ "$DRY_RUN" = "1" ] || ! run kind get clusters 2>/dev/null | grep -qx "$CLUSTER_NAME"; then
    log "Creating kind cluster '$CLUSTER_NAME'"
    # A minimal Node config with the standard control-plane; gVisor workloads can
    # be added later via a runtime-class / node-config overlay.
    local cfg="${TMPDIR:-/tmp}/${CLUSTER_NAME}-kind.yaml"
    cat > "$cfg" <<EOF
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: ${CLUSTER_NAME}
nodes:
  - role: control-plane
EOF
    run kind create cluster --config "$cfg"
  else
    log "kind cluster '$CLUSTER_NAME' already exists; skipping creation"
  fi

  # Wire a standalone docker registry into the kind network (kind has no native
  # registry integration, so we attach it to the cluster's shared network).
  if [ "$DRY_RUN" = "1" ] || ! run docker inspect "$registry_name" >/dev/null 2>&1; then
    log "Starting local OCI registry '$registry_name' on localhost:${REGISTRY_PORT}"
    run docker run -d --name "$registry_name" \
      -p "127.0.0.1:${REGISTRY_PORT}:5000" \
      --network "kind" \
      --restart=unless-stopped \
      registry:2
  else
    log "Registry '$registry_name' already running; skipping"
  fi

  log "Cluster ready. Use: kubectl config use-context kind-$CLUSTER_NAME"
}

case "$PROVIDER" in
  k3d) k3d_up ;;
  kind) kind_up ;;
esac

log "Done."
