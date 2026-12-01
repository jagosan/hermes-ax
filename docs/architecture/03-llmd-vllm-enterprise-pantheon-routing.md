# Architecture Blueprint 03: `llm-d` + `vLLM` Inference Plane & Pantheon Routing

```mermaid
flowchart LR
    Task["Hermes AX Task"] -->|"Model CRD (tier/tigger|jagular|heffalump)"| GW["K8s Gateway (InferencePool)"]
    GW --> EPP["llm-d Endpoint Picker (EPP)\nPrefix-Cache & Queue-Depth Routing"]
    EPP -->|"Stage 1: overlays/local-chunkito ($0)"| Chunkito["chunkito:11434 (llama-server)"]
    EPP -->|"Stage 2-3: overlays/vllm-gpu"| VLLM1["vLLM Pod A (Prefix Cache)"]
    EPP -->|"Stage 2-3: overlays/vllm-gpu"| VLLM2["vLLM Pod B (Prefix Cache)"]
```

## 💡 Note to Future Self: Hosting Portability
- AX `Model` and `Task` manifests target the `llm-d` Gateway Service DNS name; swapping between `overlays/local-chunkito` and `overlays/vllm-gpu` is a Kustomize overlay switch with zero agent-side changes.
