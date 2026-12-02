#!/usr/bin/env bash
#
# preflight_check.sh — Verify the host is ready to bootstrap a Hermes AX local
# Kubernetes testbed. Checks required CLIs (docker, kubectl, helm, k3d/kind)
# and sysctl neighbor-table limits that k3d/kind clusters rely on.
#
# Output is human-readable by default; pass --json for deterministic machine
# parsing (used by the unit-test suite).
#
# Usage:
#   scripts/preflight_check.sh [--provider k3d|kind] [--json]
#
set -uo pipefail

DEFAULT_PROVIDER="k3d"
PROVIDER="$DEFAULT_PROVIDER"
JSON=0

usage() {
  sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  --provider <k3d|kind>   Provider whose CLI must be present (default: k3d)"
  echo "  --json                  Emit machine-readable JSON result"
  echo "  -h|--help              Show this help"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --provider)
      PROVIDER="${2:-}"
      shift 2
      ;;
    --json)
      JSON=1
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

case "$PROVIDER" in
  k3d|kind) ;;
  *)
    echo "ERROR: --provider must be 'k3d' or 'kind' (got '$PROVIDER')" >&2
    exit 64
    ;;
esac

declare -A results=()
declare -a failures=()

check_cmd() {
  local key="$1" cmd="$2"
  if command -v "$cmd" >/dev/null 2>&1; then
    results["$key"]="ok"
  else
    results["$key"]="missing"
    failures+=("$key")
  fi
}

check_cmd "docker" "docker"
check_cmd "kubectl" "kubectl"
check_cmd "helm" "helm"
check_cmd "$PROVIDER" "$PROVIDER"

# A single cluster provider is required; the alternative is informational only.
if [ "$PROVIDER" = "k3d" ]; then
  check_cmd "kind" "kind"
elif [ "$PROVIDER" = "kind" ]; then
  check_cmd "k3d" "k3d"
fi

# ---------------------------------------------------------------------------
# Sysctl neighbor-table limits. k3d/kind rely on the kernel ARP/ND cache; low
# gc_thresh values cause "neighbour table overflow" under many-pod clusters.
# Warn cleanly if tuning is needed rather than failing outright.
# ---------------------------------------------------------------------------
NEIGH_KEYS=(
  "net.ipv4.neigh.default.gc_thresh1"
  "net.ipv4.neigh.default.gc_thresh2"
  "net.ipv4.neigh.default.gc_thresh3"
)
sysctl_ok=1
for key in "${NEIGH_KEYS[@]}"; do
  if command -v sysctl >/dev/null 2>&1; then
    val="$(sysctl -n "$key" 2>/dev/null || true)"
    if [ -z "$val" ]; then
      results["$key"]="unreadable"
      sysctl_ok=0
    else
      results["$key"]="$val"
    fi
  else
    results["$key"]="missing-sysctl"
    sysctl_ok=0
  fi
done

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
if [ "$JSON" = "1" ]; then
  # Emit sorted JSON for deterministic assertions.
  {
    printf '{'
    first=1
    for key in docker kubectl helm "$PROVIDER"; do
      if [ -n "${results[$key]:-}" ]; then
        [ "$first" = "0" ] && printf ','
        printf '"%s":"%s"' "$key" "${results[$key]}"
        first=0
      fi
    done
    for key in "${NEIGH_KEYS[@]}"; do
      [ "$first" = "0" ] && printf ','
      printf '"%s":"%s"' "$key" "${results[$key]:-unreadable}"
      first=0
    done
    printf ',"provider":"%s","sysctl_ok":%s}' "$PROVIDER" "$([ "$sysctl_ok" = "1" ] && echo true || echo false)"
    printf '\n'
  }
else
  echo "Hermes AX preflight — provider=$PROVIDER"
  echo "------------------------------"
  for key in docker kubectl helm "$PROVIDER"; do
    [ -n "${results[$key]:-}" ] && printf '  %-12s %s\n' "$key" "${results[$key]}"
  done
  echo "sysctl neighbor limits:"
  for key in "${NEIGH_KEYS[@]}"; do
    printf '  %-36s %s\n' "$key" "${results[$key]:-unreadable}"
  done
fi

# Exit non-zero if any critical CLI is missing (neighbor tuning is advisory).
if [ ${#failures[@]} -gt 0 ]; then
  echo "Missing required tools: ${failures[*]}" >&2
  exit 1
fi
exit 0
