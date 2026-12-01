# Spec 03: `llm-d` + `vLLM` Inference Plane & 100-Acre Wood Tiered Routing

## 1. Objective
Replace single-node `woods` container-swapping with a Kubernetes-native **`llm-d` + `vLLM`** inference plane (`Gateway API Inference Extension`) that implements **100-Acre Wood Engine Arbitration** across self-hosted models—while supporting a **$0-cost local bridge** to `chunkito:11434` during local development.

## 2. Architecture & Routing Contracts
- **Gateway & `InferencePool` (`inference.networking.k8s.io/v1`):**
  - Deploy `llm-d-router-gateway` (`oci://ghcr.io/llm-d/charts/llm-d-router-gateway`) with the `llm-d` Endpoint Picker (EPP) on gRPC `:9002`.
- **100-Acre Wood Tiered `InferenceObjective`s (`llm-d.ai/v1`) & AX `Model` CRDs:**
  - `tier/tigger` (`fast-coder`): High-concurrency, prefix-cache-aware routing for parallel `@tigger` AX `Task` fan-outs.
  - `tier/jagular` (`deep-moe`): Long-context (262k) architectural & debugging route with high priority for sequential `@jagular` tasks.
  - `tier/heffalump` (`colossal`): Heavy monolithic synthesis route (`InferenceModelRewrite` `llm-d.ai/v1alpha2`).
- **Dual-Mode Backend Overlay (Local Bridge vs. vLLM GPU Pool):**
  - **Local Overlay (`overlays/local-chunkito`):** Routes `InferencePool` endpoints via a Kubernetes `Service` + `EndpointSlice` (or Envoy upstream) to `chunkito` (`100.71.183.123:11434`) over Tailscale, enabling full `llm-d` EPP routing/QoS testing at `$0` GPU cost.
  - **vLLM Overlay (`overlays/vllm-gpu`):** Deploys `vLLM` replicas with KV-cache event reporting, prefix-aware routing, and optional P/D disaggregation via NIXL.

## 3. Phased Implementation Plan

### Phase 1: Gateway API Inference Extension & `llm-d` EPP Deployment
- Author `manifests/inference/namespace.yaml` and `scripts/install_llmd.sh` installing Gateway API CRDs, `InferenceObjective`/`InferenceModelRewrite` CRDs, and `llm-d-router-gateway`.
- Configure `InferencePool` definitions for `pantheon-coder-pool` and `pantheon-deep-pool`.

### Phase 2: 100-Acre Wood `Model` CRDs & Local `chunkito` Bridge
- Author AX `Model` manifests (`manifests/models/tigger.yaml`, `jagular.yaml`, `heffalump.yaml`) pointing to the `llm-d` Gateway endpoint with per-tier `InferenceObjective` headers.
- Author `manifests/inference/overlays/local-chunkito/` bridging `chunkito:11434` into the `InferencePool` without modifying any AX `Task` or `Model` manifests.

### Phase 3: `vLLM` Production Overlay & Prefix-Cache Fan-Out Benchmark
- Author `manifests/inference/overlays/vllm-gpu/` with `vLLM` `Deployment` templates (prefix caching enabled, Prometheus metrics for EPP queue-depth/KV-cache signals).
- Author `tests/test_spec03_llmd_routing.py` verifying:
  1. Requests with `tier/tigger` and `tier/jagular` headers route through `llm-d` EPP to the expected backend.
  2. Concurrent 4-task fan-out sharing a 4k+ system/repo prefix exhibits prefix-cache affinity routing in EPP metrics.

## 4. Acceptance Criteria
- AX `Task`s invoke `tigger`, `jagular`, and `heffalump` `Model` CRDs seamlessly through `llm-d` EPP.
- Switching between `overlays/local-chunkito` (`$0`) and `overlays/vllm-gpu` requires zero changes to `Workspace` or `Task` specs.
