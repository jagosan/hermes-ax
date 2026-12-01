# Spec 01: Local Zero-Cost K8s Testbed (`k3d`/`kind`), Agent Substrate & AX Control Plane

## 1. Objective
Establish a reproducible, **$0 cloud-cost** local Kubernetes testbed running **Agent Substrate** and **Google AX (`ax.io/v1alpha1`)** on homelab hardware (`beehive` or `chunkito`), with local S3-compatible snapshot storage and automated lifecycle scripts.

## 2. Technical Design & Constraints
- **Cluster Substrate:**
  - Primary: `k3d` (`v5.9.0+`, ~80–120 MB RSS/node) to avoid starving `chunkito` unified memory when resident LLMs are loaded.
  - Secondary / Parity: `kind` (`v0.27.0+`) profile matching `agent-substrate/substrate`'s `hack/create-kind-cluster.sh` when gVisor (`runsc`) kernel testing requires Kind node config.
- **Snapshot Persistence:** Local MinIO (or RustFS) S3-compatible service in `ate-storage` namespace so `atelet` can test durable `MEMORY`/`ROOTFS`/`VOLUMES` snapshots without GCS.
- **Kernel & Neighbor Table Guard:** Pre-flight script checks `net.ipv4.neigh.default.gc_thresh1/2/3` and `runsc` availability, warning cleanly if host tuning is needed.
- **Zero Cloud Credentials:** No GCP/AWS credentials mounted or required.

## 3. Phased Implementation Plan

### Phase 1: Cluster Bootstrap & Local Registry Scripts
- Create `scripts/cluster_up.sh` and `scripts/cluster_down.sh` supporting `--provider k3d|kind` (default `k3d`) and `--name hermes-ax-dev`.
- Configure a local OCI registry (`localhost:5000` / `k3d-registry.localhost:5000`) for rapid iteration on Hermes AX container images.
- Add `scripts/preflight_check.sh` verifying `docker`, `kubectl`, `k3d`/`kind`, `helm`, and sysctl neighbor table limits.

### Phase 2: Local S3 Snapshot Store & Agent Substrate Core
- Add `deploy/local/minio-snapshots.yaml` (ephemeral/PVC local S3 bucket `substrate-snapshots` with static dev credentials in K8s Secret).
- Add `scripts/install_substrate.sh` to deploy Agent Substrate (`ate-system`: `ate-api-server`, `atelet`, `atecontroller`, `atenet`, `WorkerPool` CRD) configured with `{"name":"k8s.io"}` default-deny credential provider and local S3 `objectstore-plugin`.

### Phase 3: Google AX Control Plane & Smoke Verification
- Add `scripts/install_ax.sh` to install `google/ax` CRDs (`Task`, `Workspace`, `Model`, `Gateway`) and control plane onto the cluster.
- Add `examples/01-counter-smoke.yaml` and `tests/test_spec01_smoke.py` (or shell smoke suite) that verifies:
  1. `kubectl get crds` shows both Substrate (`workerpools`) and AX (`tasks.ax.io`, `workspaces.ax.io`, `models.ax.io`, `gateways.ax.io`) CRDs.
  2. `ax apply` creates a `Task` in `Suspended` state, `ax resume` transitions it to `Ready=True`, and `ax suspend` -> `ax resume` preserves filesystem state across hibernation.

## 4. Acceptance Criteria
- `scripts/cluster_up.sh && scripts/install_substrate.sh && scripts/install_ax.sh` completes cleanly on a local machine with `$0` cloud spend.
- `tests/test_spec01_smoke.py` passes end-to-end suspend/resume verification.
- `scripts/cluster_down.sh` tears down all containers and volumes cleanly.
