# Architecture Blueprint 04: Multi-Tenant Orchestrator & GKE Portability

```mermaid
flowchart TB
    CR["Christopher Robin (cr_ax_governor.py)"] -->|"Idle >120s: ax suspend\nBudget Guard"| AX["AX Control Plane"]
    Owl["Owl (owl_orchestrator.py)"] -->|"Spawn Task Tree"| T1["atespace: tenant-alpha"]
    Owl -->|"Spawn Task Tree"| T2["atespace: tenant-beta"]
    T1 --> WP["WorkerPool (GKE Axion Arm64 ComputeClass)"]
    T2 --> WP
    WP -->|"vLLM Inference"| GPU["Spot GPU ComputeClass (Scale-to-Zero)"]
```

## 💡 Note to Future Self: Hosting Portability
- GKE deployment uses **GKE Standard** (`v1.37+`) + Custom `ComputeClass` (never GKE Autopilot, which restricts `atelet` DaemonSets and gVisor/microVM privileges).
- `scripts/gke_up.sh` is gated behind `--confirm-billable-gke` to prevent accidental cloud spend.
