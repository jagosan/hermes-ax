#!/usr/bin/env bash
#
# cluster_down.sh — Tear down the Hermes AX local Kubernetes testbed and its
# accompanying local OCI registry. Mirrors cluster_up.sh's provider/name flags.
#
# Usage:
#   scripts/cluster_down.sh [--provider k3d|kind] [--name hermes-ax-dev]
#                          [--dry-run]
#
set -euo pipefail

DEFAULT_NAME="hermes-ax-dev"
DEFAULT_PROVIDER="k3d"
DRY_RUN=0

PROVIDER="$DEFAULT_PROVIDER"
CLUSTER_NAME="$DEFAULT_NAME"

usage() {
  sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --provider <k3d|kind>   Cluster provider (default: k3d)"
  echo "  --name <name>            Cluster name (default: hermes-ax-dev)"
  echo "  --dry-run               Print commands instead of executing them"
  echo "  -h|--help              Show this help"
}

log() { printf '[cluster_down] %s\n' "$*"; }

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

case "$PROVIDER" in
  k3d|kind) ;;
  *)
    log "ERROR: --provider must be 'k3d' or 'kind' (got '$PROVIDER')" >&2
    exit 64
    ;;
esac

log "Provider=$PROVIDER name=$CLUSTER_NAME"

case "$PROVIDER" in
  k3d)
    log "Deleting k3d cluster '$CLUSTER_NAME' (removes its registry too)"
    run k3d cluster delete "$CLUSTER_NAME"
    ;;
  kind)
    registry_name="${CLUSTER_NAME}-registry"
    if docker inspect "$registry_name" >/dev/null 2>&1; then
      log "Removing registry container '$registry_name'"
      run docker rm -f "$registry_name"
    else
      log "Registry '$registry_name' not present; skipping"
    fi
    log "Deleting kind cluster '$CLUSTER_NAME'"
    run kind delete cluster --name "$CLUSTER_NAME"
    ;;
esac

log "Done."
