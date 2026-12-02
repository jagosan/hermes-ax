#!/usr/bin/env bash
#
# install_ax.sh — Install the Google AX control plane (`ax.io/v1alpha1`) onto the
# Hermes AX testbed.
#
# Installs, in dependency order:
#   1. AX CRDs          (deploy/ax/crd-ax.yaml)
#                        Task (tasks.ax.io), Workspace (workspaces.ax.io),
#                        Model (models.ax.io), Gateway (gateways.ax.io)
#   2. ax-system namespace   (deploy/ax/ax-namespace.yaml)
#   3. RBAC + shared config (deploy/ax/ax-rbac.yaml)
#   4. Control plane        (deploy/ax/ax-controlplane.yaml)
#
# Zero cloud credentials are required: the AX control plane runs entirely on the
# local k3d/kind cluster.
#
# Usage:
#   scripts/install_ax.sh [--dry-run] [--wait]
#
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$REPO/deploy"
DRY_RUN=0
WAIT=0

usage() {
  sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --dry-run   Print the kubectl apply commands without executing them"
  echo "  --wait      Block until ax-controller is ready (kubectl rollout status)"
  echo "  -h|--help  Show this help"
}

log() { printf '[install_ax] %s\n' "$*"; }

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

# --- 1. AX CRDs ------------------------------------------------------------
log "Installing Google AX CustomResourceDefinitions (tasks, workspaces, models, gateways)"
run kubectl apply -f "$DEPLOY/ax/crd-ax.yaml"

# --- 2. ax-system namespace ------------------------------------------------
log "Creating ax-system namespace"
run kubectl apply -f "$DEPLOY/ax/ax-namespace.yaml"

# --- 3. RBAC ---------------------------------------------------------------
log "Installing AX control-plane RBAC"
run kubectl apply -f "$DEPLOY/ax/ax-rbac.yaml"

# --- 4. Control plane --------------------------------------------------------
log "Deploying ax-controller"
run kubectl apply -f "$DEPLOY/ax/ax-controlplane.yaml"

if [ "$WAIT" = "1" ]; then
  log "Waiting for ax-controller rollout to complete..."
  run kubectl -n ax-system rollout status deployment/ax-controller --timeout=180s
fi

log "Done. Google AX control plane is installed in 'ax-system'."
log "Verify: kubectl get crds tasks.ax.io workspaces.ax.io models.ax.io gateways.ax.io"
