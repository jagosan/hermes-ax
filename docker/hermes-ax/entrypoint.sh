#!/usr/bin/env bash
#
# hermes-ax-entrypoint — Hermes AX container entrypoint.
#
# Dispatches between two actor lifecycles (Spec 02 Phase 1):
#
#   1. Oneshot task execution (default): runs `hermes -z` against the goal text
#      carried by an AX `Task` (`spec.goal.text`) or a workspace `AGENTS.md`.
#      The process answers one query and exits with hermes's exit code, so the
#      container is naturally idempotent and restart-safe.
#
#   2. Long-lived actor HTTP/stdio mode: starts an interactive Hermes gateway /
#      REPL that stays resident so `ax suspend` / `ax resume` can hibernate and
#      thaw a mid-session actor without losing session DB state.
#
# Zero-secrets contract: no API keys are accepted here. All outbound LLM/Git/MCP
# calls must be egress-proxied by `atenet-egress` outside the sandbox.
#
# Usage:
#   hermes-ax-entrypoint [oneshot|serve] [--dry-run]
#
set -euo pipefail

MODE="${HERMES_AX_MODE:-oneshot}"
WORKSPACE="${HERMES_AX_WORKSPACE:-/workspace}"
DRY_RUN=0
GOAL=""

usage() {
  sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Options:"
  echo "  oneshot                Run a single task via \`hermes -z\` (default)"
  echo "  serve                 Start the long-lived actor gateway/REPL"
  echo "  --dry-run             Print the resolved command instead of executing it"
  echo "  -h|--help            Show this help"
}

log() { printf '[hermes-ax-entrypoint] %s\n' "$*"; }

# Resolve the task goal from an AX `Task` spec.goal.text (env) or AGENTS.md.
resolve_goal() {
  if [ -n "${HERMES_TASK_GOAL:-}" ]; then
    GOAL="$HERMES_TASK_GOAL"
    return 0
  fi
  if [ -f "$WORKSPACE/AGENTS.md" ]; then
    # AGENTS.md drives the task: hand its full text to hermes as the prompt.
    GOAL="$(cat "$WORKSPACE/AGENTS.md")"
    return 0
  fi
  log "ERROR: no task goal provided (set HERMES_TASK_GOAL or mount an AGENTS.md)" >&2
  return 1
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
    oneshot) MODE="oneshot"; shift ;;
    serve)   MODE="serve"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log "ERROR: unknown argument: $1" >&2; usage; exit 64 ;;
  esac
done

if [ -d "$WORKSPACE" ]; then
  cd "$WORKSPACE"
fi

case "$MODE" in
  oneshot)
    resolve_goal
    # Oneshot: single prompt, final text only to stdout. Tools, memory, rules and
    # AGENTS.md in the CWD are loaded as normal; approvals are auto-bypassed.
    if [ "$DRY_RUN" = "1" ]; then
      printf '+ hermes -z %s\n' "$GOAL"
      exit 0
    fi
    exec hermes -z "$GOAL"
    ;;
  serve)
    log "Starting long-lived actor mode (ax suspend / ax resume safe)"
    # Interactive gateway/REPL that stays resident across hibernation cycles.
    if [ "$DRY_RUN" = "1" ]; then
      printf '+ hermes chat\n'
      exit 0
    fi
    exec hermes chat
    ;;
esac
