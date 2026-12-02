"""Hermes AX — Enterprise Pantheon orchestrator & cost-governor (Spec 04).

Phase 2 ships the two control-plane modules that sit above the multi-tenant
``atespace`` manifests from Phase 1:

* :mod:`owl_orchestrator`  — Owl spawns fan-out AX ``Task`` trees (Tigger
  workers + Eeyore audit + Piglet QA) from a spec YAML/Markdown contract.
* :mod:`cr_ax_governor`    — Christopher Robin runs a deterministic event loop
  enforcing idle ``ax suspend``, per-``atespace`` concurrency quotas, and daily
  budget ceilings.

Both modules are self-contained and deterministic: they never require a live AX
cluster, GPU pool, or cloud API. They operate purely on in-memory AX cluster
state (Task records + a cost-guard ledger) so unit/integration tests can drive
them with mocked state.
"""

__version__ = "0.4.2"
