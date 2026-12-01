# Spec 02: Hermes AX Runtime Image, Declarative `Workspace` & `atenet-egress` Credential Proxy

## 1. Objective
Package **Hermes Agent** as an immutable, non-root OCI image capable of running inside Agent Substrate sandboxes (`gVisor` / `Cloud Hypervisor`), wired declaratively via AX `Workspace` manifests and protected by `atenet-egress` zero-credential header injection.

## 2. Security & Isolation Contract
- **Zero Secrets in Sandbox:** The Hermes container MUST NOT receive `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GITHUB_TOKEN`, or `HF_TOKEN` in environment variables, mounted secrets, or `~/.hermes/.env`.
- **Credential Injection at Edge:** All outbound LLM and Git/MCP API calls route through `atenet-egress` (`Gateway` CRD), which matches target hostnames (e.g., `llm-d-gateway.inference.svc.cluster.local`, `api.github.com`) and injects authorization headers outside the actor's kernel boundary.
- **Default-Deny Egress:** Any outbound request to an unlisted host/IP is blocked by `atenet-egress`.
- **Snapshot-Safe State:** Hermes session DB (`state.db`), scratch dir, and workspace (`/workspace`) reside on paths compatible with `MEMORY` and `VOLUMES` snapshot layers.

## 3. Phased Implementation Plan

### Phase 1: Hermes AX Container Image & Entrypoint
- Author `docker/hermes-ax/Dockerfile` (multi-stage, non-root UID 1000, Python 3.12+, `hermes-agent` CLI + `git`, `ripgrep`, `curl`).
- Author `docker/hermes-ax/entrypoint.sh` supporting:
  - Oneshot task execution (`hermes -z` driven by AX `Task` `spec.goal.text` / `AGENTS.md`).
  - Long-lived actor HTTP/stdio mode for `ax suspend` / `ax resume` mid-session hibernation.
- Add `scripts/build_push_local.sh` to build and push to the Spec 01 local OCI registry.

### Phase 2: Declarative AX `Workspace` & `Gateway` Templates
- Author `manifests/base/workspace-hermes-pantheon.yaml` (`ax.io/v1alpha1` `Workspace`) pre-wiring target Git repo checkout, `AGENTS.md` instructions, and Hermes skill packages.
- Author `manifests/base/gateway-hermes-egress.yaml` (`ax.io/v1alpha1` `Gateway`) defining strict host allowlists and `atenet-egress` Secret-backed header injection for LLM endpoints and Git remotes.

### Phase 3: Zero-Credential & Prompt-Injection Exfiltration Test Suite
- Author `tests/test_spec02_zero_creds.py` verifying:
  1. Inspecting `/proc/self/environ` and `~/.hermes/` inside a running Hermes AX `Task` returns zero API keys or bearer tokens.
  2. Attempting an outbound `curl` to an unallowlisted host fails (blocked by `atenet-egress`).
  3. Executing a Hermes oneshot turn through the `Gateway` succeeds with credential injection at the proxy layer.

## 4. Acceptance Criteria
- Local OCI image builds and runs under gVisor (`runsc`) without root privileges.
- `tests/test_spec02_zero_creds.py` passes all 3 security & functional assertions.
