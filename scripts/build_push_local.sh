#!/usr/bin/env bash
#
# build_push_local.sh — Build the Hermes AX OCI image and push it to the local
# OCI registry wired up by Spec 01 (`scripts/cluster_up.sh`).
#
# The Spec 01 registry is exposed on the host as `localhost:5000` and inside the
# k3d cluster network as `<cluster>-registry.localhost:5000`. This script targets
# the host-facing `localhost:<port>` reference so images are immediately pullable by
# both local Docker and in-cluster workloads.
#
# Usage:
#   scripts/build_push_local.sh [--tag <tag>] [--registry <host:port>]
#                             [--hermes-version <ver>] [--dry-run]
#
set -euo pipefail

DEFAULT_TAG="latest"
DEFAULT_REGISTRY="localhost:5000"
IMAGE_NAME="hermes-ax"
HERMES_VERSION="${HERMES_AX_VERSION:-0.0.0}"
TAG="$DEFAULT_TAG"
REGISTRY="$DEFAULT_REGISTRY"
DRY_RUN=0

usage() {
  sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --tag <tag>                Image tag (default: latest)"
  echo "  --registry <host:port>     Local OCI registry (default: localhost:5000)"
  echo "  --hermes-version <ver>     hermes-agent PyPI version to bake (default: 0.0.0)"
  echo "  --dry-run                 Print commands instead of executing them"
  echo "  -h|--help                Show this help"
}

log() { printf '[build_push_local] %s\n' "$*"; }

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
    --tag)
      TAG="${2:-$DEFAULT_TAG}"
      shift 2
      ;;
    --registry)
      REGISTRY="${2:-$DEFAULT_REGISTRY}"
      shift 2
      ;;
    --hermes-version)
      HERMES_VERSION="${2:-0.0.0}"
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

if [ -z "$TAG" ]; then
  log "ERROR: --tag must not be empty" >&2
  exit 64
fi

require_cmd docker || exit 1

IMAGE_REF="${REGISTRY}/${IMAGE_NAME}:${TAG}"
log "Building ${IMAGE_REF} (hermes-agent=${HERMES_VERSION})"

# Build from the repo root so the Dockerfile context resolves `docker/hermes-ax/`.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

run docker build \
  --build-arg "HERMES_VERSION=${HERMES_VERSION}" \
  -f "${REPO_ROOT}/docker/hermes-ax/Dockerfile" \
  -t "${IMAGE_REF}" \
  "${REPO_ROOT}"

log "Pushing ${IMAGE_REF}"
run docker push "${IMAGE_REF}"

log "Done. Pull in-cluster via: ${REGISTRY}/${IMAGE_NAME}:${TAG}"
