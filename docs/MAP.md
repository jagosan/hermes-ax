# Structural Symbol Map (Hermes AX)

## Architecture & Subsystems
- `docs/architecture/`: Architectural decision records, Mermaid topologies, and hosting portability notes.
- `specs/`: Modular functional contracts (`00`–`04`) for subagent delegation.

## Specifications Index
- `specs/00-system-architecture.md` — Enterprise Pantheon on AX, Agent Substrate & llm-d overview.
- `specs/01-local-k8s-ax-substrate-sandbox.md` — Local zero-cost `k3d`/`kind` cluster, Agent Substrate & AX control plane.
- `specs/02-hermes-ax-runtime-image-and-workspace.md` — Hermes OCI image, declarative `Workspace`s, and `atenet-egress` zero-credential proxy.
- `specs/03-llmd-vllm-enterprise-pantheon-routing.md` — `llm-d` Gateway API Inference Extension (`InferencePool`, EPP) + `vLLM` / `chunkito` hybrid routing.
- `specs/04-multi-tenant-pantheon-orchestrator-and-gke-portability.md` — Multi-tenant `atespace` orchestration, cost guardrails & dormant GKE ComputeClass/Terraform pack.

## Deploy Manifests & Scripts
- `deploy/local/minio-snapshots.yaml` — Local MinIO S3 store (`ate-storage`), bucket `substrate-snapshots`, static dev creds in K8s Secret.
- `deploy/substrate/` — Agent Substrate control plane: WorkerPool CRD, `ate-api-server`, `atecontroller`, `atelet`, `atenet` + RBAC & shared config.
- `scripts/install_substrate.sh` — Installs MinIO store then `ate-system` substrate components (default-deny `{"name":"k8s.io"}` credential provider + local S3 objectstore plugin).
- `deploy/ax/` — Google AX control plane: CRDs (`tasks.ax.io`, `workspaces.ax.io`, `models.ax.io`, `gateways.ax.io`), namespace, RBAC & `ax-controller`.
- `scripts/install_ax.sh` — Installs the Google AX CRDs and `ax-system` control plane (Task/Workspace/Model/Gateway) supporting `ax suspend` / `ax resume`.
- `examples/01-counter-smoke.yaml` — Counter Workspace + Task pair driving suspend/resume hibernation smoke verification.
- `tests/test_spec01_smoke.py` — Self-contained AX CRD, control-plane & suspend/resume lifecycle smoke suite.
- `tests/test_spec03_phase1.py` — Self-contained Gateway API Inference Extension & llm-d EPP deployment tests (namespace, InferencePools, install script dry-run).

## Hermes AX Runtime Image (Spec 02)
- `docker/hermes-ax/Dockerfile` — Multi-stage, non-root (UID 1000) `python:3.12-slim` image packaging the `hermes-agent` CLI + `git`, `ripgrep`, `curl`.
- `docker/hermes-ax/entrypoint.sh` — Entrypoint dispatching oneshot task execution (`hermes -z` from AX `Task` `spec.goal.text` / `AGENTS.md`) vs long-lived actor HTTP/stdio mode for `ax suspend` / `ax resume`.
- `scripts/build_push_local.sh` — Builds & pushes `hermes-ax:<tag>` to the Spec 01 local OCI registry (`localhost:5000`).
- `manifests/base/workspace-hermes-pantheon.yaml` — `ax.io/v1alpha1` `Workspace` pre-wiring Git repo checkout, `AGENTS.md`, and Hermes skill packages into every bound Task.
- `manifests/base/gateway-hermes-egress.yaml` — `ax.io/v1alpha1` `Gateway` with strict default-deny host allowlists and `atenet-egress` Secret-backed header injection (`ate-secret://k8s.io/...`) for LLM endpoints & Git remotes.
- `manifests/inference/namespace.yaml` — Dedicated `inference` namespace hosting the llm-d Gateway API Inference Extension plane (Spec 03).
- `manifests/inference/pantheon-coder-pool.yaml` — `InferencePool` (`inference.networking.k8s.io/v1`) for high-concurrency prefix-aware @tigger fan-outs, selecting `app.kubernetes.io/name: pantheon-coder` pods via the llm-d EPP on gRPC :9002.
- `manifests/inference/pantheon-deep-pool.yaml` — `InferencePool` for long-context @jagular / colossal @heffalump routes, selecting `app.kubernetes.io/name: pantheon-deep` pods via the same EPP Service.
- `scripts/install_llmd.sh` — Installs Gateway API CRDs, llm-d router CRDs (`inferenceobjectives`, `inferencemodelrewrites`), the `inference` namespace & both InferencePools, then deploys `oci://ghcr.io/llm-d/charts/llm-d-router-gateway` (EPP on gRPC :9002).
- `manifests/tenants/atespace-template.yaml` — Multi-tenant `atespace` template (Spec 04): per-tenant Namespace, bound WorkerPool, OpenFGA tuples & scoped `atenet-egress` RBAC grants.
- `scripts/provision_tenant.sh` — Renders `atespace-template.yaml` for a tenant (`--dry-run` prints YAML) and applies the isolated atespace, WorkerPool, OpenFGA tuples & egress grants.
- `tests/test_spec04_isolation.py` — Self-contained cross-tenant isolation suite (tenant A cannot `ax describe`/`ax ssh` or read Secrets of tenant B).

## Components & Modules
- `src/hermes_ax/owl_orchestrator.py` — Enterprise Owl orchestrator (Spec 04 Phase 2): parses a spec YAML/Markdown contract and fans out an AX `Task` tree (`<name>-tigger-worker-N`, `<name>-eeyore-audit`, `<name>-piglet-qa`), all starting `spec.suspend: true`.
- `src/hermes_ax/cr_ax_governor.py` — Christopher Robin AX governor (Spec 04 Phase 2): deterministic event loop enforcing idle `ax suspend` (>120s or blocked-on-human), per-`atespace` concurrency quotas, and daily budget ceilings via a `cr_cost_guard` ledger.
- `tests/test_spec04_governor.py` — Self-contained governor suite (idle-suspend, quota, budget ceiling, integration fan-out) driven with mocked/local AX cluster state.
