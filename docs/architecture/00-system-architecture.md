# Architecture Blueprint 00: Enterprise Pantheon on Google AX, Agent Substrate & llm-d

## Component Topology

```mermaid
flowchart TB
    subgraph ControlPlane["Control Plane (atespace-scoped via OpenFGA)"]
        CR["🎈 Christopher Robin\n(Quota / Idle Suspend / Cost Guard)"]
        Owl["🦉 Owl Orchestrator\n(ax apply / Task Tree)"]
        AX["AX Control Plane\n(Task, Workspace, Model, Gateway)"]
        CR --> AX
        Owl --> AX
    end

    subgraph Substrate["Agent Substrate Data Plane (gVisor / microVM)"]
        AteAPI["ate-api-server + atecontroller"]
        Atelet["atelet DaemonSet\n(Snapshot / Resume <500ms)"]
        Pool["WorkerPool\n(🐯 Tigger / 🐆 Jagular / 🫏 Eeyore Pods)"]
        Egress["atenet-egress Proxy\n(SPIFFE JWT + Secret Injection)"]
        AX --> AteAPI
        AteAPI --> Atelet
        Atelet --> Pool
        Pool -->|"Default-Deny Egress"| Egress
    end

    subgraph Inference["Inference Plane (llm-d + vLLM / Local Bridge)"]
        GW["K8s Gateway + InferencePool"]
        EPP["llm-d Endpoint Picker (EPP)\n(KV Prefix-Cache & QoS Routing)"]
        Local["Stage 1: chunkito:11434\n(llama-server Bridge)"]
        VLLM["Stage 2-3: vLLM GPU Pool\n(Tigger / Jagular / Heffalump)"]
        Egress -->|"Allowed LLM Host"| GW
        GW --> EPP
        EPP -->|"Dev ($0)"| Local
        EPP -->|"GKE/GPU"| VLLM
    end
```

## 💡 Note to Future Self: Hosting Portability
- **Local vs. GKE:** AX `Task`, `Workspace`, `Model`, and `Gateway` manifests remain identical across Stage 1 (`k3d`/`kind`) and Stage 3 (GKE Standard). Only infrastructure bindings swap:
  - **Snapshot Store:** Local MinIO/RustFS S3 endpoint (`Stage 1`) → GCS bucket (`Stage 3`).
  - **Inference Backend:** `chunkito:11434` Service bridge (`Stage 1`) → in-cluster `vLLM` `Deployment`s behind `InferencePool` (`Stage 2–3`).
  - **Worker Nodes:** Local Docker/k3s nodes (`Stage 1`) → GKE Axion Arm64 `ComputeClass` (`Stage 3`).
- **Kubernetes Version Target:** Anchor all manifests and local clusters to current stable Kubernetes (`v1.37.x` / `k3s v1.35+`) and Gateway API Inference Extension `v1` (`inference.networking.k8s.io/v1`).
