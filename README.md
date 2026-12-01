# Hermes AX — Enterprise Multi-Tenant Pantheon on Google AX, Agent Substrate & llm-d

Declarative, zero-trust orchestration of Hermes Agent swarms using Google [AX](https://github.com/google/ax) (`ax.io/v1alpha1`) and [Agent Substrate](https://github.com/agent-substrate/substrate), backed by self-hosted `vLLM` + [`llm-d`](https://llm-d.ai/) inference pools.

This project expands the homelab **100-Acre Wood** multi-agent strategy (tiered model routing, deterministic governance, and hardware/cost guardrails) into a multi-tenant, cloud-portable Kubernetes architecture—engineered **local-first ($0 cloud burn)** on `k3d`/`kind` + `chunkito` before deploying to GKE Standard.

---

## Project Navigation & Specs
- **Symbol Map:** [`docs/MAP.md`](docs/MAP.md)
- **Modular Specs:** [`specs/README.md`](specs/README.md)
- **Architecture Blueprints:** [`docs/architecture/`](docs/architecture/)
- **Macro-Goal:** `/home/jagosan/obsidian/vault/goals/GOAL-HAX-001-enterprise-pantheon-ax.md`
- **Vault Incubator:** `/home/jagosan/obsidian/vault/projects/hermes-ax/`
- **Kanban Board:** `/home/jagosan/obsidian/vault/boards/Kanban-HermesAX.md`

## Core Architecture Mapping
| 100-Acre Wood Role | Enterprise K8s / AX / llm-d Primitive |
|---|---|
| **Owl** (Orchestrator) | Top-level AX `Task` / Control-plane planner spawning child `Task` trees |
| **Tigger** (Parallel Swarm) | Fan-out AX `Task`s bound to shared `Workspace`, routed via `llm-d` prefix-aware EPP |
| **Jagular** (Deep Hunter) | Serial long-context AX `Task` routed to `tier/deep-moe` `InferenceObjective` |
| **Heffalump** (Colossal) | High-memory reasoning route (`tier/colossal`) |
| **Eeyore** / **Piglet** (Audit/QA) | Read-only `Workspace` AX `Task`s with restricted `atenet-egress` |
| **Christopher Robin** (Governor) | Per-`atespace` OpenFGA quotas, idle `ax suspend`, and `$0`-safe cost ceilings |
