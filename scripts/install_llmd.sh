#!/usr/bin/env bash
#
# install_llmd.sh — Deploy the llm-d Gateway API Inference Extension plane onto
# the Hermes AX testbed.
#
# Installs, in dependency order:
#   1. Gateway API CRDs          (gateway.networking.k8s.io v1 + the Inference
#                                Extension `inferencepools.inference.networking.k8s.io`)
#   2. llm-d router CRDs         (`inferenceobjectives.llm-d.ai`,
#                                `inferencemodelrewrites.llm-d.ai`)
#   3. inference namespace       (manifests/inference/namespace.yaml)
#   4. InferencePools           (pantheon-coder-pool, pantheon-deep-pool)
#   5. llm-d-router-gateway     (oci://ghcr.io/llm-d/charts/llm-d-router-gateway
#                                with the Endpoint Picker on gRPC :9002)
#
# Zero cloud credentials are required: routing runs entirely on the local k3d/kind
# cluster, with downstream backend overlays (`local-chunkito` / `vllm-gpu`)
# applied in later phases.
#
# Usage:
#   scripts/install_llmd.sh [--dry-run] [--wait]
#
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INFERENCE="$REPO/manifests/inference"
NAMESPACE="inference"
CHART_REPO="oci://ghcr.io/llm-d/charts"
CHART_NAME="llm-d-router-gateway"
RELEASE_NAME="${CHART_NAME}"
DRY_RUN=0
WAIT=0

usage() {
  sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --dry-run   Print the kubectl/helm commands without executing them"
  echo "  --wait      Block until the EPP deployment is ready (kubectl rollout status)"
  echo "  -h|--help  Show this help"
}

log() { printf '[install_llmd] %s\n' "$*"; }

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

# Dry-run only prints the commands, so it must not require a cluster CLI.
if [ "$DRY_RUN" != "1" ]; then
  for cmd in kubectl helm; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "ERROR: required command not found: $cmd" >&2
      exit 127
    fi
  done
fi

# --- 1. Gateway API CRDs ------------------------------------------------------
log "Installing Gateway API CRDs (gateway.networking.k8s.io v1 + Inference Extension)"
run kubectl apply -f "https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.2.0/standard-install.yaml"
run kubectl apply --server-side \
  -f "https://raw.githubusercontent.com/llm-d/llm-d-router/main/config/crd/bases/inference.networking.k8s.io_inferencepools.yaml"

# --- 2. llm-d router CRDs -----------------------------------------------------
log "Installing llm-d router CRDs (inferenceobjectives, inferencemodelrewrites)"
for crd in inferenceobjectives inferencemodelrewrites; do
  run kubectl apply --server-side \
    -f "https://raw.githubusercontent.com/llm-d/llm-d-router/main/config/crd/bases/llm-d.ai_${crd}.yaml"
done

# --- 3. inference namespace ----------------------------------------------------
log "Creating $NAMESPACE namespace"
run kubectl apply -f "$INFERENCE/namespace.yaml"

# --- 4. InferencePools --------------------------------------------------------
log "Configuring InferencePools (pantheon-coder-pool, pantheon-deep-pool)"
for pool in pantheon-coder-pool pantheon-deep-pool; do
  run kubectl apply -f "$INFERENCE/$pool.yaml"
done

# --- 5. llm-d-router-gateway ---------------------------------------------------
log "Deploying $RELEASE_NAME via Helm chart $CHART_REPO/$CHART_NAME"
run helm upgrade --install "$RELEASE_NAME" "$CHART_REPO/$CHART_NAME" \
  --namespace "$NAMESPACE" \
  --set router.epp.grpcPort=9002 \
  --wait

if [ "$WAIT" = "1" ]; then
  log "Waiting for EPP rollout to complete..."
  run kubectl -n "$NAMESPACE" rollout status deployment/"$RELEASE_NAME"-epp --timeout=180s
fi

log "Done. llm-d Gateway API Inference Extension is installed in '$NAMESPACE'."
log "Verify: kubectl get inferencepool -n $NAMESPACE && kubectl get crds inferencepools.inference.networking.k8s.io inferenceobjectives.llm-d.ai"
