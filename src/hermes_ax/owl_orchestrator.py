#!/usr/bin/env python3
"""Enterprise Owl orchestrator — spawn fan-out AX ``Task`` trees from a spec contract.

Owl (the outer-loop architect) reads a feature specification written as either:

* **YAML** — a compact structured contract::

      name: spec04-governor
      atespace: tenant-alpha
      goal: |
        Implement SPEC-HAX-004 Phase 2 governor with idle-suspend, quotas,
        and budget ceilings.
      workers: 3            # fan-out hint; orchestrator config governs by default
      audit: true           # include an @eeyore adversarial audit Task
      qa: true             # include a @piglet QA verification Task

* **Markdown** — the repository's ``specs/<NN>-<slug>.md`` style, where Owl
  derives the contract from the frontmatter / headings and fan-out parameters are
  supplied explicitly.

From that single contract Owl fans out an AX ``Task`` tree (mirroring the
``tasks.ax.io/v1alpha1`` CRD schema in ``deploy/ax/crd-ax.yaml``):

* ``<name>-tigger-worker-N`` — implementation workers (count = ``workers``).
* ``<name>-eeyore-audit``    — adversarial security / edge-case audit.
* ``<name>-piglet-qa``        — fast test-result verification.

Every generated Task carries ``spec.suspend: true`` so it lands Suspended and the
Christopher Robin governor (``cr_ax_governor.py``) decides when to resume —
consistent with the AX suspend/resume lifecycle. This module is deterministic and
self-contained; no live cluster, GPU pool, or ``ax`` CLI is required.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List

try:
    import yaml as _yaml  # type: ignore
except ImportError:  # pragma: no cover
    _yaml = None


# AX Task CRD contract (mirrors deploy/ax/crd-ax.yaml).
AX_API_VERSION = "ax.io/v1alpha1"
TASK_KIND = "Task"

# Fan-out tiers (persona -> role). Tigger workers implement, Eeyore audits,
# Piglet QA — the three AX Task tree branches from Spec 04 Phase 2.
WORKER_TIER = "tier/tigger"
AUDIT_TIER = "tier/eeyore"
QA_TIER = "tier/piglet"

DEFAULT_WORKERS = 3


@dataclass(frozen=True)
class OwlContract:
    """Normalized spec contract Owl fans a Task tree out from."""

    name: str
    atespace: str
    goal: str
    workers: int = DEFAULT_WORKERS
    audit: bool = True
    qa: bool = True


@dataclass(frozen=True)
class AxTask:
    """A single AX ``Task`` in the fan-out tree (dict-compatible view)."""

    name: str
    atespace: str
    goal: str
    tier: str
    suspend: bool = True

    def to_dict(self) -> Dict[str, object]:
        return {
            "apiVersion": AX_API_VERSION,
            "kind": TASK_KIND,
            "metadata": {"name": self.name, "atespace": self.atespace},
            "spec": {
                "goal": {"text": self.goal},
                "modelRef": {"tier": self.tier},
                "suspend": self.suspend,
            },
        }


def parse_yaml_contract(text: str) -> OwlContract:
    """Parse a YAML spec contract into an :class:`OwlContract`.

    Raises ``ValueError`` on malformed or missing required fields.
    """
    if _yaml is None:
        raise ImportError("PyYAML is required to parse YAML contracts")
    data = _yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("contract must be a mapping (top-level document)")
    name = data.get("name")
    atespace = data.get("atespace")
    goal = data.get("goal")
    if not name or not isinstance(name, str):
        raise ValueError("contract 'name' is required")
    if not atespace or not isinstance(atespace, str):
        raise ValueError("contract 'atespace' is required")
    if not goal or not isinstance(goal, str):
        raise ValueError("contract 'goal' is required")
    workers = int(data.get("workers", DEFAULT_WORKERS))
    if workers < 1:
        raise ValueError("contract 'workers' must be >= 1")
    audit = bool(data.get("audit", True))
    qa = bool(data.get("qa", True))
    return OwlContract(
        name=name,
        atespace=atespace,
        goal=goal.strip(),
        workers=workers,
        audit=audit,
        qa=qa,
    )


def parse_markdown_contract(text: str, *, name: str, atespace: str,
                          workers: int = DEFAULT_WORKERS,
                          audit: bool = True, qa: bool = True) -> OwlContract:
    """Parse a Markdown spec (``specs/<NN>-<slug>.md`` style).

    ``name`` / ``atespace`` must be supplied explicitly since they are not always
    embedded in the spec body; ``goal`` is extracted from the first non-empty
    paragraph after the ``## Objective`` heading.
    """
    goal = _extract_objective(text)
    if not goal:
        raise ValueError("Markdown contract must contain an '## Objective' section")
    return OwlContract(
        name=name,
        atespace=atespace,
        goal=goal,
        workers=max(1, int(workers)),
        audit=bool(audit),
        qa=bool(qa),
    )


def _extract_objective(text: str) -> str:
    """Pull the text of the first ``## Objective`` paragraph from Markdown."""
    # Strip YAML frontmatter (--- ... ---) so it never pollutes the goal.
    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, flags=re.DOTALL)
    # Trailing text on the heading line is allowed ("## Objective: Foo"), but the
    # capture must start at the first paragraph line — never let a greedy ``\\s*``
    # swallow the blank line and the paragraph's opening sentence.
    match = re.search(r"##\s*Objective[^\n]*\n+([^#].*)", body,
                     flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    paragraph = match.group(1).strip()
    # Cut at the next heading or blank-line-separated section.
    cut = re.split(r"\n\s*\n|^\s*#", paragraph, maxsplit=1)[0]
    return " ".join(cut.split())


class OwlOrchestrator:
    """Fans out an AX ``Task`` tree from a spec contract.

    Deterministic: the same contract always yields the same task tree (stable
    ordering, stable names). No external side effects.
    """

    def __init__(self, *, workers: int = DEFAULT_WORKERS,
                 audit: bool = True, qa: bool = True) -> None:
        self.workers = max(1, int(workers))
        self.audit = bool(audit)
        self.qa = bool(qa)

    def from_yaml(self, text: str) -> List[AxTask]:
        contract = parse_yaml_contract(text)
        # The orchestrator's configured fan-out parameters (workers/audit/qa) win;
        # the YAML supplies identity + goal. This mirrors ``from_markdown`` and
        # keeps fan-out deterministic from a single source of truth.
        effective = OwlContract(
            name=contract.name,
            atespace=contract.atespace,
            goal=contract.goal,
            workers=self.workers,
            audit=self.audit,
            qa=self.qa,
        )
        return self.fan_out(effective)

    def from_markdown(self, text: str, *, name: str, atespace: str) -> List[AxTask]:
        contract = parse_markdown_contract(
            text, name=name, atespace=atespace,
            workers=self.workers, audit=self.audit, qa=self.qa,
        )
        return self.fan_out(contract)

    def fan_out(self, contract: OwlContract) -> List[AxTask]:
        """Build the Task tree for a normalized contract.

        Order is stable and deterministic:
        1. ``tigger-worker-N`` implementation tasks (N = 0..workers-1).
        2. ``eeyore-audit`` task (if ``audit``).
        3. ``piglet-qa`` task (if ``qa``).
        """
        tasks: List[AxTask] = []
        for i in range(contract.workers):
            tasks.append(AxTask(
                name=f"{contract.name}-tigger-worker-{i}",
                atespace=contract.atespace,
                goal=_worker_goal(contract, i),
                tier=WORKER_TIER,
            ))
        if contract.audit:
            tasks.append(AxTask(
                name=f"{contract.name}-eeyore-audit",
                atespace=contract.atespace,
                goal=_audit_goal(contract),
                tier=AUDIT_TIER,
            ))
        if contract.qa:
            tasks.append(AxTask(
                name=f"{contract.name}-piglet-qa",
                atespace=contract.atespace,
                goal=_qa_goal(contract),
                tier=QA_TIER,
            ))
        return tasks

    def render_yaml(self, contract: OwlContract) -> str:
        """Render the fan-out tree as a multi-document YAML stream (``ax apply -f``)."""
        if _yaml is None:
            raise ImportError("PyYAML is required to render YAML")
        docs = [t.to_dict() for t in self.fan_out(contract)]
        return "---\n".join(_yaml.safe_dump(d, sort_keys=False) for d in docs)


def _worker_goal(contract: OwlContract, index: int) -> str:
    return (
        f"[{contract.name}/tigger-worker-{index}] {contract.goal}\n"
        f"Implement the assigned slice of the spec contract in atespace "
        f"{contract.atespace}. Verify your changes locally before reporting."
    )


def _audit_goal(contract: OwlContract) -> str:
    return (
        f"[{contract.name}/eeyore-audit] Adversarial audit of the fan-out tree "
        f"in atespace {contract.atespace}: input sanitization, edge cases, and "
        f"zero-secret contract. Report findings without mutating worker output."
    )


def _qa_goal(contract: OwlContract) -> str:
    return (
        f"[{contract.name}/piglet-qa] Fast verification of the fan-out tree in "
        f"atespace {contract.atespace}: run the test suite, confirm zero "
        f"unhandled exceptions, and summarize results."
    )
