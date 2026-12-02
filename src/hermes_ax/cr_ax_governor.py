#!/usr/bin/env python3
"""Christopher Robin AX governor — deterministic idle-suspend / quota / budget loop.

The governor is a pure-Python event loop over an in-memory model of the local AX
cluster (the ``atespace``s and their ``Task`` records). It enforces Spec 04 §2:

1. **Idle suspend** — any ``Task`` idle longer than ``IDLE_SUSPEND_S`` (default
   ``120s``) or blocked on human approval is suspended via ``ax suspend``,
   reclaiming worker capacity immediately.
2. **Per-``atespace`` concurrency quotas** — a tenant may never exceed its
   configured number of concurrently *Running* Tasks; new resumes are refused once
   the quota is reached.
3. **Daily budget ceilings** — a ``cr_cost_guard`` ledger (per-``atespace``
   token/cost totals) blocks new ``ax resume`` / ``ax apply`` dispatches when a
   tenant exceeds its ceiling, falling back to self-hosted tiers or suspending
   cleanly.

The loop is deterministic and side-effect free: it never requires a live AX
cluster, GPU pool, or cloud API. Tests drive it with mocked cluster state.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

IDLE_SUSPEND_S = 120
DEFAULT_BUDGET_CEILING_TOKENS = 1_000_000


@dataclass(frozen=True)
class AxTaskRecord:
    """In-memory snapshot of one AX ``Task`` in an atespace."""

    name: str
    atespace: str
    last_active_ts: float = 0.0
    blocked_on_human: bool = False
    state: str = "Running"  # Running | Suspended


@dataclass(frozen=True)
class GovernorAction:
    """A discrete transition the governor decided on one tick."""

    kind: str  # suspend | resume | resume_rejected | apply | apply_rejected
    task_name: Optional[str] = None
    atespace: str = ""
    reason: str = ""


@dataclass
class CostGuardLedger:
    """``cr_cost_guard`` adapter — per-atespace daily token/cost totals."""

    ceilings_tokens: Dict[str, int] = field(default_factory=dict)
    used_tokens: Dict[str, int] = field(default_factory=dict)

    def record(self, atespace: str, tokens: int) -> None:
        """Add ``tokens`` to the tenant's daily total (clamped non-negative)."""
        self.used_tokens[atespace] = self.used_tokens.get(atespace, 0) + max(
            0, tokens
        )

    def ceiling(self, atespace: str) -> int:
        return self.ceilings_tokens.get(
            atespace, DEFAULT_BUDGET_CEILING_TOKENS
        )

    def over_budget(self, atespace: str) -> bool:
        """True when the tenant's spend meets or exceeds its daily ceiling."""
        return self.used_tokens.get(atespace, 0) >= self.ceiling(atespace)


class CrAxGovernor:
    """Deterministic Christopher Robin event loop over mocked AX cluster state.

    ``now`` is injected by the caller (defaulting to :func:`time.time`) so tests
    can drive idle-suspend deterministically without sleeping.
    """

    def __init__(
        self,
        *,
        idle_suspend_s: float = IDLE_SUSPEND_S,
        concurrency_quotas: Optional[Dict[str, int]] = None,
        ledger: Optional[CostGuardLedger] = None,
    ) -> None:
        self.idle_suspend_s = max(0.0, idle_suspend_s)
        self.concurrency_quotas = dict(concurrency_quotas or {})
        self.ledger = ledger if ledger is not None else CostGuardLedger()
        self.tasks: Dict[str, AxTaskRecord] = {}
        self._clock: Callable[[], float] = time.time

    # -- clock injection ----------------------------------------------------------
    def set_clock(self, fn: Callable[[], float]) -> None:
        """Override the monotonic clock (tests inject a deterministic fake)."""
        self._clock = fn

    def _now(self) -> float:
        return self._clock()

    # -- task registry ------------------------------------------------------------
    def register(self, record: AxTaskRecord) -> None:
        """Insert a Task record verbatim (no admission gating — used for seeding)."""
        if not record.name or not record.atespace:
            raise ValueError("task name and atespace are required")
        self.tasks[record.name] = record

    def running_count(self, atespace: str) -> int:
        return sum(
            1 for t in self.tasks.values()
            if t.atespace == atespace and t.state == "Running"
        )

    # -- admission control ---------------------------------------------------------
    def can_dispatch(self, atespace: str) -> Tuple[bool, str]:
        """Admit a resume/apply for ``atespace`` subject to quota + budget.

        Returns ``(ok, reason)`` where ``ok=False`` means the dispatch must be
        blocked (fall back to self-hosted tiers or suspend cleanly).
        """
        # Budget ceiling: hard spend gate first.
        if self.ledger.over_budget(atespace):
            return False, "daily budget ceiling exceeded"

        # Concurrency quota: per-atespace Running cap.
        quota = self.concurrency_quotas.get(atespace)
        if quota is not None and self.running_count(atespace) >= quota:
            return False, f"concurrency quota {quota} reached"

        return True, "ok"

    def apply(self, record: AxTaskRecord) -> GovernorAction:
        """Dispatch a brand-new Task (``ax apply``), gated by the same rules."""
        ok, reason = self.can_dispatch(record.atespace)
        if not ok:
            return GovernorAction(
                kind="apply_rejected", task_name=record.name,
                atespace=record.atespace, reason=reason,
            )
        self.tasks[record.name] = record
        return GovernorAction(
            kind="apply", task_name=record.name,
            atespace=record.atespace, reason="ok",
        )

    def resume(self, name: str) -> GovernorAction:
        """Attempt to resume a Suspended task; refused if quota/budget blocks."""
        task = self.tasks.get(name)
        if task is None:
            raise KeyError(f"unknown task {name!r}")
        ok, reason = self.can_dispatch(task.atespace)
        if not ok:
            return GovernorAction(
                kind="resume_rejected", task_name=name,
                atespace=task.atespace, reason=reason,
            )
        resumed = AxTaskRecord(
            name=task.name,
            atespace=task.atespace,
            last_active_ts=self._now(),
            blocked_on_human=False,
            state="Running",
        )
        self.tasks[name] = resumed
        return GovernorAction(
            kind="resume", task_name=name, atespace=task.atespace, reason="ok"
        )

    def suspend(self, name: str) -> GovernorAction:
        """Explicitly ``ax suspend`` a running task."""
        task = self.tasks.get(name)
        if task is None:
            raise KeyError(f"unknown task {name!r}")
        parked = AxTaskRecord(
            name=task.name,
            atespace=task.atespace,
            last_active_ts=task.last_active_ts,
            blocked_on_human=task.blocked_on_human,
            state="Suspended",
        )
        self.tasks[name] = parked
        return GovernorAction(
            kind="suspend", task_name=name, atespace=task.atespace, reason="explicit"
        )

    # -- idle-suspend sweep -------------------------------------------------------
    def should_suspend(self, record: AxTaskRecord) -> bool:
        """Idle > threshold OR blocked on human approval => suspend."""
        if record.blocked_on_human:
            return True
        return (self._now() - record.last_active_ts) > self.idle_suspend_s

    def sweep_idle(self, *, now: Optional[float] = None) -> List[GovernorAction]:
        """One deterministic pass over all Running tasks; suspend idle/blocked ones.

        Returns the list of ``suspend`` actions taken this sweep. Tasks already
        Suspended are skipped. ``now`` may be injected (defaults to the live
        clock) so tests drive idle-suspend deterministically.
        """
        reference = now if now is not None else self._now()
        actions: List[GovernorAction] = []
        for name, task in list(self.tasks.items()):
            if task.state != "Running":
                continue
            idle_for = reference - task.last_active_ts
            blocked = task.blocked_on_human
            if blocked or idle_for > self.idle_suspend_s:
                parked = AxTaskRecord(
                    name=task.name,
                    atespace=task.atespace,
                    last_active_ts=task.last_active_ts,
                    blocked_on_human=task.blocked_on_human,
                    state="Suspended",
                )
                self.tasks[name] = parked
                reason = (
                    "blocked on human approval"
                    if blocked
                    else f"idle > {self.idle_suspend_s:.0f}s"
                )
                actions.append(GovernorAction(
                    kind="suspend", task_name=name,
                    atespace=task.atespace, reason=reason,
                ))
        return actions
