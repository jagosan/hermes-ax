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

## Components & Modules
- TBD (Implementation begins after spec approval under Spec 01).
