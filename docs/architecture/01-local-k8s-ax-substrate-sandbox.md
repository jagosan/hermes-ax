# Architecture Blueprint 01: Local K8s Testbed, Agent Substrate & AX Control Plane

```mermaid
flowchart LR
    Host["Local Host (beehive / chunkito)"] --> K3D["k3d / kind Cluster (K8s v1.37+)"]
    K3D --> Reg["Local OCI Registry (:5000)"]
    K3D --> S3["MinIO Local S3\n(substrate-snapshots)"]
    K3D --> Sub["ate-system\n(ate-api-server, atecontroller, atelet, atenet)"]
    K3D --> AX["ax-system\n(Task, Workspace, Model, Gateway)"]
    AX --> Sub
    Sub -->|"MEMORY/ROOTFS Snapshots"| S3
```

## 💡 Note to Future Self: Hosting Portability
- `scripts/cluster_up.sh` defaults to `k3d` for minimal RAM overhead (~80–120 MB/node) on Strix Halo unified-memory hosts; `--provider kind` provides full `gVisor` parity.
- Replacing `deploy/local/minio-snapshots.yaml` with a GCS bucket is the only storage change required for Stage 3 GKE.
