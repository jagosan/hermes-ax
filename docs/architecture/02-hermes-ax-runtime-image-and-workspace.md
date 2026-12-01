# Architecture Blueprint 02: Hermes AX Runtime & `atenet-egress` Zero-Credential Proxy

```mermaid
sequenceDiagram
    participant Task as Hermes AX Task (gVisor Sandbox)
    participant Egress as atenet-egress (Gateway PEP)
    participant Secret as K8s Secret (atenet-system)
    participant LLM as llm-d Gateway / External API

    Note over Task: Zero API keys in env or rootfs
    Task->>Egress: POST /v1/chat/completions (no Auth header)
    Egress->>Egress: Verify SPIFFE ID + atespace allowlist
    Egress->>Secret: Fetch credential (outside sandbox)
    Egress->>LLM: Forward + Inject Authorization header
    LLM-->>Task: Streamed response
```

## 💡 Note to Future Self: Hosting Portability
- The `hermes-ax` OCI image is architecture-neutral (`linux/amd64`, `linux/arm64`) so the exact same image runs on local x86_64 (`beehive`/`chunkito`) and GKE Axion Arm64 (`c4a`) `ComputeClass` nodes.
