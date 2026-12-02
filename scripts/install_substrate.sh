#!/usr/bin/env bash
#
# install_substrate.sh — Deploy Agent Substrate (`ate-system`) and its local MinIO
# snapshot store onto the Hermes AX testbed.
#
# Installs, in dependency order:
#   1. Local MinIO S3 store  (deploy/local/minio-snapshots.yaml)
#   2. WorkerPool CRD         (deploy/substrate/crd-workerpool.yaml)
#   3. ate-system namespace   (deploy/substrate/ate-namespace.yaml)
#   4. RBAC + shared config  (deploy/substrate/ate-rbac.yaml,
#                            deploy/substrate/atelet-config.yaml)
#   5. Control plane         (deploy/substrate/ate-api-server.yaml,
#                            deploy/substrate/atecontroller.yaml,
#                            deploy/substrate/atelet.yaml,
#                            deploy/substrate/atenet.yaml)
#
# The atelet runtime is configured with a DEFAULT-DENY `{"name":"k8s.io"}`
# credential provider and a local S3 objectstore plugin pointing at the
# `substrate-snapshots` bucket — no GCP/AWS credentials are mounted.
#
# Usage:
#   scripts/install_substrate.sh [--dry-run] [--wait]
#
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$REPO/deploy"
DRY_RUN=0
WAIT=0

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --dry-run   Print the kubectl apply commands without executing them"
  echo "  --wait      Block until ate-api-server is ready (kubectl rollout status)"
  echo "  -h|--help  Show this help"
}

log() { printf '[install_substrate] %s\n' "$*"; }

run() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '+ %s\n' "$*"
    return 0
  fi
  "$@"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --wait)
      WAIT=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      usage
      exit 64
      ;;
  esac
done

if ! command -v kubectl >/dev/null 2>&1; then
  echo "ERROR: required command not found: kubectl" >&2
  exit 127
fi

# --- 1. Local MinIO S3 snapshot store ---------------------------------------
log "Applying local MinIO S3 snapshot store (ate-storage)"
run kubectl apply -f "$DEPLOY/local/minio-snapshots.yaml"

# --- 2. WorkerPool CRD ------------------------------------------------------
log "Installing WorkerPool CustomResourceDefinition"
run kubectl apply -f "$DEPLOY/substrate/crd-workerpool.yaml"

# --- 3. ate-system namespace ------------------------------------------------
log "Creating ate-system namespace"
run kubectl apply -f "$DEPLOY/substrate/ate-namespace.yaml"

# --- 4. RBAC + shared config -------------------------------------------------
log "Installing control-plane RBAC and shared substrate config"
run kubectl apply -f "$DEPLOY/substrate/ate-rbac.yaml"
run kubectl apply -f "$DEPLOY/substrate/atelet-config.yaml"

# --- 5. Control plane components ----------------------------------------------
log "Deploying ate-api-server, atecontroller, atelet, atenet"
for manifest in \
  ate-api-server.yaml \
  atecontroller.yaml \
  atelet.yaml \
  atenet.yaml
do
  run kubectl apply -f "$DEPLOY/substrate/$manifest"
done

if [ "$WAIT" = "1" ]; then
  log "Waiting for ate-api-server rollout to complete..."
  run kubectl -n ate-system rollout status deployment/ate-api-server --timeout=180s
fi

log "Done. Agent Substrate is installed in 'ate-system'."
log "Verify: kubectl get crds workerpools.substrate.dev"
