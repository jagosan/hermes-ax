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

## Hermes AX Runtime Image (Spec 02)
- `docker/hermes-ax/Dockerfile` — Multi-stage, non-root (UID 1000) `python:3.12-slim` image packaging the `hermes-agent` CLI + `git`, `ripgrep`, `curl`.
- `docker/hermes-ax/entrypoint.sh` — Entrypoint dispatching oneshot task execution (`hermes -z` from AX `Task` `spec.goal.text` / `AGENTS.md`) vs long-lived actor HTTP/stdio mode for `ax suspend` / `ax resume`.
- `scripts/build_push_local.sh` — Builds & pushes `hermes-ax:<tag>` to the Spec 01 local OCI registry (`localhost:5000`).
- `manifests/base/workspace-hermes-pantheon.yaml` — `ax.io/v1alpha1` `Workspace` pre-wiring Git repo checkout, `AGENTS.md`, and Hermes skill packages into every bound Task.
- `manifests/base/gateway-hermes-egress.yaml` — `ax.io/v1alpha1` `Gateway` with strict default-deny host allowlists and `atenet-egress` Secret-backed header injection (`ate-secret://k8s.io/...`) for LLM endpoints & Git remotes.

## Components & Modules
- TBD (Implementation continues under Spec 01).
