#!/usr/bin/env python3
"""Unit + integration tests for SPEC-HAX-004 Phase 2: Owl orchestrator & AX governor.

These tests are self-contained and deterministic. They exercise the two enterprise
control-plane modules in ``src/hermes_ax`` against *mocked/local* AX cluster
state — no live cluster, GPU pool, or ``ax`` CLI is required:

* :mod:`owl_orchestrator`  — Owl fans out an AX ``Task`` tree (Tigger workers +
  Eeyore audit + Piglet QA) from a spec YAML/Markdown contract.
* :mod:`cr_ax_governor`    — Christopher Robin enforces idle ``ax suspend``,
  per-``atespace`` concurrency quotas, and daily budget ceilings.

The governor's clock is injected so idle-suspend is verified without sleeping.
"""

import os
import sys
import unittest

# Make the self-contained source package importable (repo has no install step).
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from hermes_ax.owl_orchestrator import (  # noqa: E402
    AX_API_VERSION,
    TASK_KIND,
    WORKER_TIER,
    AUDIT_TIER,
    QA_TIER,
    OwlContract,
    OwlOrchestrator,
    parse_markdown_contract,
    parse_yaml_contract,
)
from hermes_ax.cr_ax_governor import (  # noqa: E402
    IDLE_SUSPEND_S,
    AxTaskRecord,
    CostGuardLedger,
    CrAxGovernor,
)

# A canonical Spec 04 YAML contract for the governor milestone.
GOVERNOR_YAML = """
name: spec04-governor
atespace: tenant-alpha
goal: |
  Implement SPEC-HAX-004 Phase 2 enterprise Owl & Christopher Robin AX governor:
  idle ax suspend, per-atespace concurrency quotas, and daily budget ceilings.
workers: 3
audit: true
qa: true
"""

# A canonical Spec 04 Markdown contract (specs/<NN>-<slug>.md style).
GOVERNOR_MD = """---
title: Multi-Tenant Pantheon Orchestrator & GKE Portability
atespace: tenant-beta
---

## Objective

Build the Enterprise Hundred-Acre-Wood Orchestrator (Owl + Christopher Robin)
to manage multi-tenant AX Task trees across isolated atespaces, enforcing
per-tenant token/compute budgets with automatic ax suspend.

## Phase 2

Author owl_orchestrator.py and cr_ax_governor.py.
"""


class OwlYamlContractTestCase(unittest.TestCase):
    """parse_yaml_contract — structured YAML spec contract."""

    def test_parses_canonical_contract(self):
        c = parse_yaml_contract(GOVERNOR_YAML)
        self.assertEqual(c.name, "spec04-governor")
        self.assertEqual(c.atespace, "tenant-alpha")
        self.assertIn("idle ax suspend", c.goal)
        self.assertEqual(c.workers, 3)
        self.assertTrue(c.audit)
        self.assertTrue(c.qa)

    def test_defaults_workers_to_three_when_omitted(self):
        c = parse_yaml_contract(
            "name: foo\natespace: tenant-alpha\ngoal: bar\n"
        )
        self.assertEqual(c.workers, 3)

    def test_missing_name_rejected(self):
        with self.assertRaises(ValueError):
            parse_yaml_contract("atespace: tenant-alpha\ngoal: bar\n")

    def test_missing_goal_rejected(self):
        with self.assertRaises(ValueError):
            parse_yaml_contract("name: foo\natespace: tenant-alpha\n")

    def test_zero_workers_rejected(self):
        with self.assertRaises(ValueError):
            parse_yaml_contract(
                "name: foo\natespace: tenant-alpha\ngoal: bar\nworkers: 0\n"
            )


class OwlMarkdownContractTestCase(unittest.TestCase):
    """parse_markdown_contract — Markdown spec (specs/<NN>-<slug>.md style)."""

    def test_extracts_objective_and_explicit_fields(self):
        c = parse_markdown_contract(
            GOVERNOR_MD, name="spec04-governor", atespace="tenant-beta",
            workers=2, audit=False, qa=True,
        )
        self.assertEqual(c.name, "spec04-governor")
        self.assertEqual(c.atespace, "tenant-beta")
        self.assertIn("Enterprise Hundred-Acre-Wood Orchestrator", c.goal)
        self.assertEqual(c.workers, 2)
        self.assertFalse(c.audit)
        self.assertTrue(c.qa)

    def test_missing_objective_rejected(self):
        with self.assertRaises(ValueError):
            parse_markdown_contract(
                "## Phase 2\nno objective here",
                name="x", atespace="tenant-alpha",
            )


class OwlFanOutTestCase(unittest.TestCase):
    """OwlOrchestrator.fan_out — AX Task tree structure."""

    def setUp(self):
        self.owl = OwlOrchestrator(workers=3, audit=True, qa=True)

    def test_yaml_contract_fans_out_full_tree(self):
        tasks = self.owl.from_yaml(GOVERNOR_YAML)
        # 3 tigger workers + 1 eeyore audit + 1 piglet QA.
        self.assertEqual(len(tasks), 5)
        names = [t.name for t in tasks]
        self.assertEqual(
            names,
            [
                "spec04-governor-tigger-worker-0",
                "spec04-governor-tigger-worker-1",
                "spec04-governor-tigger-worker-2",
                "spec04-governor-eeyore-audit",
                "spec04-governor-piglet-qa",
            ],
        )

    def test_workers_tier_is_tigger(self):
        tasks = [t for t in self.owl.from_yaml(GOVERNOR_YAML)
                 if t.name.startswith("spec04-governor-tigger")]
        self.assertEqual(len(tasks), 3)
        for t in tasks:
            self.assertEqual(t.tier, WORKER_TIER)

    def test_audit_and_qa_tiers(self):
        tasks = self.owl.from_yaml(GOVERNOR_YAML)
        audit = next(t for t in tasks if "eeyore" in t.name)
        qa = next(t for t in tasks if "piglet" in t.name)
        self.assertEqual(audit.tier, AUDIT_TIER)
        self.assertEqual(qa.tier, QA_TIER)

    def test_all_tasks_suspend_initial(self):
        for t in self.owl.from_yaml(GOVERNOR_YAML):
            self.assertTrue(t.suspend, f"{t.name} must start suspended")

    def test_markdown_contract_fans_out(self):
        tasks = self.owl.from_markdown(
            GOVERNOR_MD, name="spec04-governor", atespace="tenant-beta"
        )
        # Default orchestrator: 3 workers + audit + qa.
        self.assertEqual(len(tasks), 5)
        for t in tasks:
            self.assertEqual(t.atespace, "tenant-beta")

    def test_disabling_audit_and_qa_shrinks_tree(self):
        owl = OwlOrchestrator(workers=2, audit=False, qa=False)
        contract = OwlContract(
            name="spec04-governor", atespace="tenant-alpha",
            goal="govern the pantheon", workers=2, audit=False, qa=False,
        )
        tasks = owl.fan_out(contract)
        # Only the 2 tigger workers remain.
        self.assertEqual(len(tasks), 2)


class OwlTaskDictTestCase(unittest.TestCase):
    """AxTask.to_dict — AX CRD schema fidelity (deploy/ax/crd-ax.yaml)."""

    def test_task_dict_matches_ax_schema(self):
        owl = OwlOrchestrator(workers=1, audit=False, qa=False)
        tasks = owl.from_yaml(GOVERNOR_YAML)
        d = tasks[0].to_dict()
        self.assertEqual(d["apiVersion"], AX_API_VERSION)
        self.assertEqual(d["kind"], TASK_KIND)
        self.assertEqual(d["metadata"]["name"],
                         "spec04-governor-tigger-worker-0")
        self.assertEqual(d["metadata"]["atespace"], "tenant-alpha")
        self.assertTrue(d["spec"]["suspend"])
        self.assertIn("goal", d["spec"])


class GovernorIdleSuspendTestCase(unittest.TestCase):
    """Christopher Robin idle ax suspend (Spec 04 §2)."""

    def setUp(self):
        self.gov = CrAxGovernor(idle_suspend_s=IDLE_SUSPEND_S)

    def test_idle_task_suspended_after_threshold(self):
        self.gov.register(AxTaskRecord(
            name="spec04-governor-tigger-worker-0",
            atespace="tenant-alpha",
            last_active_ts=0.0,  # idle since epoch
        ))
        actions = self.gov.sweep_idle(now=IDLE_SUSPEND_S + 1)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].kind, "suspend")
        self.assertEqual(self.gov.tasks[
            "spec04-governor-tigger-worker-0"].state, "Suspended")

    def test_recently_active_task_not_suspended(self):
        self.gov.register(AxTaskRecord(
            name="active-task", atespace="tenant-alpha",
            last_active_ts=100.0,
        ))
        actions = self.gov.sweep_idle(now=150.0)  # only 50s idle
        self.assertEqual(actions, [])
        self.assertEqual(self.gov.tasks["active-task"].state, "Running")

    def test_blocked_on_human_suspended_immediately(self):
        self.gov.register(AxTaskRecord(
            name="blocked-task", atespace="tenant-alpha",
            last_active_ts=100.0, blocked_on_human=True,
        ))
        actions = self.gov.sweep_idle(now=100.0)  # zero idle
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].reason, "blocked on human approval")
        self.assertEqual(self.gov.tasks["blocked-task"].state, "Suspended")

    def test_already_suspended_task_not_reswept(self):
        self.gov.register(AxTaskRecord(
            name="parked", atespace="tenant-alpha",
            last_active_ts=0.0, state="Suspended",
        ))
        actions = self.gov.sweep_idle(now=9999.0)
        self.assertEqual(actions, [])
        self.assertEqual(self.gov.tasks["parked"].state, "Suspended")


class GovernorConcurrencyQuotaTestCase(unittest.TestCase):
    """Per-atespace concurrency quotas (Spec 04 §2)."""

    def setUp(self):
        self.gov = CrAxGovernor(
            idle_suspend_s=IDLE_SUSPEND_S,
            concurrency_quotas={"tenant-alpha": 2},
        )

    def _running(self, name, atespace="tenant-alpha"):
        return AxTaskRecord(name=name, atespace=atespace)

    def test_dispatch_within_quota_admitted(self):
        self.gov.register(self._running("a"))
        action = self.gov.apply(self._running("b"))
        self.assertEqual(action.kind, "apply")
        self.assertEqual(action.reason, "ok")

    def test_dispatch_over_quota_rejected(self):
        self.gov.register(self._running("a"))
        self.gov.register(self._running("b"))  # quota = 2
        action = self.gov.apply(self._running("c"))
        self.assertEqual(action.kind, "apply_rejected")
        self.assertIn("concurrency quota", action.reason)

    def test_resume_over_quota_rejected(self):
        self.gov.register(self._running("a"))
        self.gov.register(self._running("b"))
        # Park a third task, then try to resume it.
        self.gov.register(AxTaskRecord(
            name="c", atespace="tenant-alpha", state="Suspended",
        ))
        action = self.gov.resume("c")
        self.assertEqual(action.kind, "resume_rejected")
        self.assertIn("concurrency quota", action.reason)

    def test_quotas_are_per_atespace(self):
        # tenant-beta has no quota cap -> unlimited.
        gov_beta = CrAxGovernor(concurrency_quotas={"tenant-alpha": 1})
        for i in range(4):
            act = gov_beta.apply(self._running(f"b{i}", "tenant-beta"))
            self.assertEqual(act.kind, "apply")


class GovernorBudgetCeilingTestCase(unittest.TestCase):
    """Daily budget ceilings via the cr_cost_guard ledger (Spec 04 §2)."""

    def setUp(self):
        self.ledger = CostGuardLedger(
            ceilings_tokens={"tenant-alpha": 1_000},
        )
        self.gov = CrAxGovernor(ledger=self.ledger)

    def test_dispatch_blocked_when_over_budget(self):
        # Spend past the ceiling.
        for _ in range(3):
            self.ledger.record("tenant-alpha", 400)
        action = self.gov.apply(AxTaskRecord(
            name="expensive", atespace="tenant-alpha",
        ))
        self.assertEqual(action.kind, "apply_rejected")
        self.assertIn("budget ceiling", action.reason)

    def test_dispatch_admitted_under_budget(self):
        self.ledger.record("tenant-alpha", 100)
        action = self.gov.apply(AxTaskRecord(
            name="cheap", atespace="tenant-alpha",
        ))
        self.assertEqual(action.kind, "apply")
        self.assertEqual(action.reason, "ok")

    def test_resume_blocked_when_over_budget(self):
        self.ledger.record("tenant-alpha", 1_000)
        self.gov.register(AxTaskRecord(
            name="parked", atespace="tenant-alpha", state="Suspended",
        ))
        action = self.gov.resume("parked")
        self.assertEqual(action.kind, "resume_rejected")

    def test_ledger_records_clamp_negative_tokens(self):
        # Negative token totals must never corrupt the daily ledger.
        self.ledger.record("tenant-alpha", -500)
        self.assertEqual(self.ledger.used_tokens["tenant-alpha"], 0)


class GovernorIntegrationTestCase(unittest.TestCase):
    """End-to-end: fan out a tree, then govern it as an event loop."""

    def test_full_pipeline_fanout_then_idle_suspend(self):
        owl = OwlOrchestrator(workers=3, audit=True, qa=True)
        tasks = owl.from_yaml(GOVERNOR_YAML)

        gov = CrAxGovernor(idle_suspend_s=120)
        # Apply the whole fan-out tree (all admitted).
        for t in tasks:
            action = gov.apply(AxTaskRecord(
                name=t.name, atespace=t.atespace,
                last_active_ts=0.0,
            ))
            self.assertEqual(action.kind, "apply", f"{t.name} rejected: {action.reason}")

        # Every task is idle since epoch -> one sweep suspends all 5.
        actions = gov.sweep_idle(now=121.0)
        self.assertEqual(len(actions), 5)
        for a in actions:
            self.assertEqual(a.kind, "suspend")
            self.assertIn("idle >", a.reason)

        # After suspension, the cluster holds zero Running tasks.
        self.assertEqual(gov.running_count("tenant-alpha"), 0)


if __name__ == "__main__":
    unittest.main()
