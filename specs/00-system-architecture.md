# Spec 00: System Architecture — Hermes on Google AX, Agent Substrate & llm-d

## 1. High-Level Vision
Expand the homelab **100-Acre Wood** multi-agent orchestration pattern (tiered model arbitration, deterministic governance, and strict cost guardrails) into a **multi-tenant, enterprise-grade Kubernetes platform** powered by:
1. **Google AX (`google/ax`, `ax.io/v1alpha1`)**: Declarative control plane for agentic `Task`, `Workspace`, `Model`, and `Gateway` primitives.
2. **Agent Substrate (`agent-substrate/substrate`)**: Zero-trust, high-density sandboxed actor runtime (`gVisor` / `Cloud Hypervisor`) with sub-500ms `suspend`/`resume` (`MEMORY` + `ROOTFS` + `VOLUMES` snapshots), SPIFFE cryptographic identities, OpenFGA per-`atespace` authorization, and `atenet-egress` credential injection outside the sandbox.
3. **`llm-d` + `vLLM` Inference Plane**: Kubernetes-native Gateway API Inference Extension (`InferencePool`, Endpoint Picker `EPP`, `InferenceObjective`, `InferenceModelRewrite`) providing KV prefix-cache-aware routing, prefill/decode disaggregation, and multi-tenant QoS fairness.

## 2. Zero-Cloud-Bill Progression Strategy
To avoid expensive GKE GPU and node bills during exploration and early integration, all contracts must run identically across three progressive stages:
- **Stage 1 — Local Zero-Cost Dev (`$0/mo`):** Local `k3d` (primary, ~80–120 MB RSS/node) or `kind` (gVisor parity) cluster on homelab hardware (`beehive` / `chunkito`). Local MinIO/RustFS object storage replaces GCS for Substrate snapshots. `llm-d` EPP routes inference requests to existing `chunkito:11434` (`llama-server`) endpoints via an internal Service/Gateway bridge.
- **Stage 2 — Hybrid / Ephemeral Spot Validation (`<$10/run`):** Dormant GKE Standard (v1.37+) Terraform/gcloud pack with Spot GPU pools + Axion Arm64 `WorkerPool`s, spun up strictly for integration/scale tests and destroyed immediately via automated teardown.
- **Stage 3 — Production Enterprise GKE:** Multi-tenant GKE Standard with Custom `ComputeClass`es, `vLLM` + `llm-d` GPU pools, Filestore RWX agent volumes, GCS snapshot durability, and Cloud IAM / OIDC federation.

## 3. 100-Acre Wood Enterprise Mapping
| Homelab Persona | Enterprise AX / Substrate / llm-d Role |
|---|---|
| **🦉 Owl** | Top-level AX `Task` or external orchestrator spawning child `Task` trees per spec phase |
| **🐰 Rabbit** | Lightweight AX `Task` decomposing specs into dependency graphs |
| **🐯 Tigger** | `N` concurrent AX `Task`s sharing a `Workspace`, routed via `llm-d` `InferenceObjective` (`tier/fast-coder`, prefix-cache-aware) |
| **🐆 Jagular** | Serial long-context AX `Task` routed to `tier/deep-moe` |
| **🐘 Heffalump** | High-capacity reasoning route (`tier/colossal`) |
| **🫏 Eeyore / 🐷 Piglet** | Read-only `Workspace` AX `Task`s with restricted `atenet-egress` for security audit & QA |
| **🎈 Christopher Robin** | Per-`atespace` OpenFGA quota enforcer, idle `ax suspend` trigger, and budget circuit breaker |

## 4. Non-Functional Targets
- **Sandbox Isolation:** Zero credentials inside any actor container (`env`, `/proc`, rootfs); all API keys/tokens injected by `atenet-egress`.
- **Activation Latency:** `< 500ms` warm actor resume from node-local snapshot; `10x+` actor-to-worker multiplexing ratio.
- **Prefix-Cache Hit Rate:** `>= 80%` KV-cache prefix reuse across parallel `@tigger` fan-out tasks sharing a repo `Workspace`.
- **Cloud Spend During Specs 01–03:** `$0.00` (100% local `k3d`/`kind` + `chunkito`).
