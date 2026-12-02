#!/usr/bin/env bash
#
# provision_tenant.sh — Create an isolated `atespace` for a single tenant.
#
# Renders manifests/tenants/atespace-template.yaml with `${TENANT_NAME}` replaced
# by the requested tenant, producing in dependency order:
#   1. a dedicated atespace Namespace,
#   2. a WorkerPool bound inside that atespace,
#   3. OpenFGA authorization tuples scoping ownership/read to the tenant's own
#      atespace object, and
#   4. scoped `atenet-egress` namespace grants (RBAC Role + RoleBinding).
#
# The rendered document set is deterministic and self-contained: no live cluster,
# registry, or GPU pool is required to render it (`--dry-run` prints the YAML).
#
# Usage:
#   scripts/provision_tenant.sh <tenant> [--dry-run] [--wait]
#
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMPLATE="$REPO/manifests/tenants/atespace-template.yaml"
DRY_RUN=0
WAIT=0

usage() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --dry-run   Print the rendered tenant YAML without applying it"
  echo "  --wait      Block until the WorkerPool is ready (kubectl rollout status)"
  echo "  -h|--help  Show this help"
}

log() { printf '[provision_tenant] %s\n' "$*"; }

TENANT=""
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
      if [ -z "$TENANT" ]; then
        TENANT="$1"
      else
        echo "ERROR: unknown argument: $1" >&2
        usage
        exit 64
      fi
      shift
      ;;
  esac
done
if [ -z "$TENANT" ]; then
  echo "ERROR: missing tenant name (e.g. tenant-alpha)" >&2
  usage
  exit 65
fi

# Tenant names are DNS-1123 subdomain labels; reject anything that could break
# out of the template or namespace boundary.
if ! [[ "$TENANT" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]]; then
  echo "ERROR: invalid tenant name '$TENANT' (must match [a-z0-9]([-a-z0-9]*[a-z0-9])?)" >&2
  exit 66
fi

if [ ! -f "$TEMPLATE" ]; then
  echo "ERROR: template not found: $TEMPLATE" >&2
  exit 67
fi

render() {
  sed "s/\${TENANT_NAME}/${TENANT}/g" "$TEMPLATE"
}

# --- Dry-run: print the rendered multi-doc YAML and stop -----------------------
if [ "$DRY_RUN" = "1" ]; then
  render
  exit 0
fi

for cmd in kubectl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: required command not found: $cmd" >&2
    exit 127
  fi
done

log "Provisioning tenant '${TENANT}' atespace"
render | kubectl apply -f -

if [ "$WAIT" = "1" ]; then
  log "Waiting for WorkerPool to become ready..."
  kubectl -n "atespace-${TENANT}" rollout status workerpool/workerpool-"${TENANT}" --timeout=180s
fi

log "Done. Tenant '${TENANT}' is isolated in atespace 'atespace-${TENANT}'."
log "Verify: kubectl get ns atespace-${TENANT} && kubectl -n ate-system get configmap openfga-tuples-${TENANT}"
