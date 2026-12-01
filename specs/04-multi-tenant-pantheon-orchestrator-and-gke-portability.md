# Spec 04: Multi-Tenant Pantheon Orchestrator, Cost Guardrails & GKE Portability

## 1. Objective
Build the **Enterprise 100-Acre Wood Orchestrator** (`Owl` + `Christopher Robin`) to manage multi-tenant AX `Task` trees across isolated `atespace`s, enforce per-tenant token/compute budgets with automatic `ax suspend`, and deliver a **dormant GKE Standard portability pack** that incurs `$0` until explicitly deployed.

## 2. Multi-Tenancy & Cost Guardrail Contract
- **Atespace Isolation:** Each tenant (`tenant-alpha`, `tenant-beta`, `homelab-prod`) runs in a dedicated `atespace` with OpenFGA authorization, scoped `atenet-egress` Secret policies, and `InferenceObjective` priority weights.
- **Idle-Suspend & Scale-to-Zero:** Christopher Robin (`cr_ax_governor.py`) monitors active `Task`s; any `Task` idle > `IDLE_SUSPEND_S` (default `120s`) or blocked on human approval is suspended via `ax suspend`, reclaiming worker capacity immediately.
- **Hard Spend Ceiling:** Per-`atespace` daily token/cost ledger (`cr_cost_guard` adapter) blocks new `ax resume` / `ax apply` dispatches if a tenant exceeds its configured ceiling, falling back to self-hosted `llm-d` tiers or suspending cleanly.
- **GKE Standard Portability (Dormant by Default):**
  - Separate **Cluster Mode** (GKE Standard `v1.37+`—never Autopilot, which restricts `atelet`/gVisor/DaemonSet privileges) from **Node Auto-Provisioning** (`ComputeClass`: Axion Arm64 `c4a` for `WorkerPool` sandboxes + Spot GPU `ComputeClass` with scale-to-zero for `vLLM`).
  - Include GCP Billing Budget alert (`$25` / `$50` thresholds) and a one-command `scripts/gke_teardown.sh` to prevent runaway cloud bills.

## 3. Phased Implementation Plan

### Phase 1: Multi-Tenant `atespace` & OpenFGA Policy Templates
- Author `manifests/tenants/atespace-template.yaml` and `scripts/provision_tenant.sh` creating isolated `atespace`s, `WorkerPool` bindings, OpenFGA tuples, and `atenet-egress` namespace grants.
- Author `tests/test_spec04_isolation.py` verifying cross-tenant isolation (tenant A cannot `ax describe`/`ax ssh` or read Secrets belonging to tenant B).

### Phase 2: Enterprise Owl & Christopher Robin AX Governor
- Author `src/hermes_ax/owl_orchestrator.py`: spawns fan-out AX `Task` trees (`Tigger` workers + `Eeyore` audit + `Piglet` QA) from a spec YAML/Markdown contract.
- Author `src/hermes_ax/cr_ax_governor.py`: deterministic Python event loop enforcing idle `ax suspend`, per-`atespace` concurrency quotas, and daily budget ceilings.
- Add unit + integration tests (`tests/test_spec04_governor.py`) using mocked/local AX cluster state.

### Phase 3: Dormant GKE Standard + ComputeClass + Terraform Pack
- Author `infra/gke/` (Terraform + `ComputeClass` manifests for Axion Arm64 sandbox pools, Spot GPU `vLLM` pools, GCS snapshot bucket, and Filestore RWX agent volumes).
- Author `scripts/gke_up.sh` (requires explicit `--confirm-billable-gke` flag) and `scripts/gke_teardown.sh`.
- Validate Terraform (`terraform fmt -check`, `terraform validate`) and K8s manifests (`kubectl apply --dry-run=client`) locally with `$0` cloud deployment.

## 4. Acceptance Criteria
- Multi-tenant `atespace` isolation and idle-suspend governor pass all automated tests locally.
- GKE Terraform and `ComputeClass` manifests pass static validation (`dry-run=client`) with `$0` cloud resources provisioned until user explicitly runs `gke_up.sh --confirm-billable-gke`.
