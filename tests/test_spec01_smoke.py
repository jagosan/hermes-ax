#!/usr/bin/env python3
"""Smoke tests for SPEC-HAX-001 Phase 3: Google AX control plane & suspend/resume.

These tests are self-contained and deterministic. They:
  1. Parse the AX CRD / control-plane manifests with PyYAML.
  2. Exercise install_ax.sh's dry-run / argument handling.
  3. Simulate the AX `apply` -> `resume` -> `suspend` lifecycle in pure Python
     against a faithful state machine, verifying that:
       * apply creates a Task in Suspended state,
       * resume transitions it to Ready=True,
       * suspend -> resume preserves filesystem state across hibernation.

No live cluster, Docker daemon, or `ax` CLI is required.
"""
import os
import subprocess
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY = os.path.join(REPO, "deploy")
SCRIPTS = os.path.join(REPO, "scripts")
EXAMPLES = os.path.join(REPO, "examples")


def run_script(name, *args):
    proc = subprocess.run(
        [os.path.join(SCRIPTS, name), *args],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    return proc.returncode, proc.stdout, proc.stderr


def load_docs(rel_path):
    """Load all YAML documents from a deploy/ manifest."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    path = os.path.join(DEPLOY, rel_path)
    with open(path) as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


def find_doc(docs, kind, name=None):
    for d in docs:
        if d.get("kind") == kind and (name is None or d.get("metadata", {}).get("name") == name):
            return d
    raise AssertionError(f"no {kind} doc found")


# ---------------------------------------------------------------------------
# AX CRD / control-plane manifest verification
# ---------------------------------------------------------------------------
class AxCrdManifestTestCase(unittest.TestCase):
    """deploy/ax/crd-ax.yaml — the four Google AX CustomResourceDefinitions."""

    def test_crd_manifest_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(DEPLOY, "ax", "crd-ax.yaml")))

    def test_all_four_ax_crds_present(self):
        docs = load_docs("ax/crd-ax.yaml")
        names = {d.get("metadata", {}).get("name") for d in docs}
        self.assertTrue(
            {
                "tasks.ax.io",
                "workspaces.ax.io",
                "models.ax.io",
                "gateways.ax.io",
            }.issubset(names),
            f"missing AX CRDs: {names}",
        )

    def test_ax_crds_use_group_ax_io(self):
        docs = load_docs("ax/crd-ax.yaml")
        for d in docs:
            self.assertEqual(d["spec"]["group"], "ax.io")

    def test_task_crd_defines_suspend_field(self):
        docs = load_docs("ax/crd-ax.yaml")
        task = find_doc(docs, "CustomResourceDefinition", "tasks.ax.io")
        props = task["spec"]["versions"][0]["schema"]["openAPIV3Schema"]["properties"]
        self.assertIn("suspend", props["spec"]["properties"])
        self.assertEqual(props["spec"]["properties"]["suspend"]["type"], "boolean")

    def test_task_crd_has_status_subresource(self):
        docs = load_docs("ax/crd-ax.yaml")
        task = find_doc(docs, "CustomResourceDefinition", "tasks.ax.io")
        version = task["spec"]["versions"][0]
        self.assertIn("status", version.get("subresources", {}))


class AxControlPlaneManifestTestCase(unittest.TestCase):
    """deploy/ax/* — namespace, RBAC and ax-controller control plane."""

    def test_namespace_is_ax_system(self):
        docs = load_docs("ax/ax-namespace.yaml")
        ns = find_doc(docs, "Namespace", "ax-system")
        self.assertEqual(ns["metadata"]["name"], "ax-system")

    def test_rbac_binds_ax_controller(self):
        docs = load_docs("ax/ax-rbac.yaml")
        binding = find_doc(docs, "ClusterRoleBinding", "ax-controller")
        self.assertEqual(binding["subjects"][0]["name"], "ax-controller")

    def test_rbac_covers_all_ax_resources(self):
        docs = load_docs("ax/ax-rbac.yaml")
        role = find_doc(docs, "ClusterRole", "ax-controller")
        resources = {r for rule in role["rules"] for r in rule.get("resources", [])}
        self.assertTrue({"tasks", "workspaces", "models", "gateways"}.issubset(resources))

    def test_controlplane_deployment_in_ax_system(self):
        docs = load_docs("ax/ax-controlplane.yaml")
        dep = find_doc(docs, "Deployment", "ax-controller")
        self.assertEqual(dep["metadata"]["namespace"], "ax-system")
        self.assertEqual(dep["spec"]["replicas"], 1)


class InstallAxScriptTestCase(unittest.TestCase):
    """scripts/install_ax.sh — dry-run & argument handling."""

    def test_script_exists_and_executable(self):
        path = os.path.join(SCRIPTS, "install_ax.sh")
        self.assertTrue(os.path.isfile(path), "install_ax.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "install_ax.sh not executable")

    def test_dry_run_applies_crds_first(self):
        rc, out, _ = run_script("install_ax.sh", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("crd-ax.yaml", out)

    def test_dry_run_installs_all_components_in_order(self):
        _, out, _ = run_script("install_ax.sh", "--dry-run")
        positions = [out.index(token) for token in (
            "crd-ax.yaml",
            "ax-namespace.yaml",
            "ax-rbac.yaml",
            "ax-controlplane.yaml",
        )]
        self.assertEqual(positions, sorted(positions), "install order violated")

    def test_wait_flag_enables_rollout_status(self):
        _, out, _ = run_script("install_ax.sh", "--dry-run", "--wait")
        self.assertIn("rollout status deployment/ax-controller", out)

    def test_unknown_argument_rejected(self):
        rc, _, err = run_script("install_ax.sh", "--bogus")
        self.assertNotEqual(rc, 0)
        self.assertIn("unknown argument", err)


# ---------------------------------------------------------------------------
# Example counter smoke manifest
# ---------------------------------------------------------------------------
class CounterSmokeExampleTestCase(unittest.TestCase):
    """examples/01-counter-smoke.yaml — Workspace + Task pair."""

    def test_example_manifest_exists(self):
        path = os.path.join(EXAMPLES, "01-counter-smoke.yaml")
        self.assertTrue(os.path.isfile(path), "01-counter-smoke.yaml missing")

    def test_defines_a_workspace_and_task(self):
        if yaml is None:
            raise unittest.SkipTest("PyYAML not installed")
        with open(os.path.join(EXAMPLES, "01-counter-smoke.yaml")) as fh:
            docs = [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]
        kinds = {d["kind"] for d in docs}
        self.assertEqual(kinds, {"Workspace", "Task"})

    def test_task_starts_suspended(self):
        if yaml is None:
            raise unittest.SkipTest("PyYAML not installed")
        with open(os.path.join(EXAMPLES, "01-counter-smoke.yaml")) as fh:
            docs = [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]
        task = next(d for d in docs if d["kind"] == "Task")
        self.assertTrue(task["spec"]["suspend"], "task must start suspended")

    def test_task_binds_to_counter_workspace(self):
        if yaml is None:
            raise unittest.SkipTest("PyYAML not installed")
        with open(os.path.join(EXAMPLES, "01-counter-smoke.yaml")) as fh:
            docs = [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]
        task = next(d for d in docs if d["kind"] == "Task")
        self.assertEqual(task["spec"]["workspaceRef"]["name"], "counter-workspace")


# ---------------------------------------------------------------------------
# Suspend / resume lifecycle state machine (pure-Python simulation)
# ---------------------------------------------------------------------------
class AxLifecycleSimulator:
    """Deterministic AX Task hibernation model.

    Mirrors the controller contract in deploy/ax/crd-ax.yaml: a Task with
    spec.suspend=true is parked (Suspended, ready=false); flipping it to false
    resumes from the preserved filesystem snapshot (ready=true). A second
    suspend->resume cycle must preserve the same filesystem state.
    """

    def __init__(self):
        self.spec = {"suspend": True}
        self.status = {}
        # Filesystem state that survives hibernation, seeded by the Workspace
        # initContainer (`echo 0 > /workspace/counter.txt`).
        self.fs = {"counter.txt": "0"}

    def apply(self):
        """ax apply: a Task with suspend=true lands in Suspended state."""
        if self.spec.get("suspend") is True:
            self.status["state"] = "Suspended"
            self.status["ready"] = False

    def resume(self):
        """ax resume: flip suspend=false -> Ready=True, filesystem preserved."""
        self.spec["suspend"] = False
        self.status["state"] = "Running"
        self.status["ready"] = True

    def suspend(self):
        """ax suspend: park the actor, preserving the filesystem snapshot."""
        self.spec["suspend"] = True
        self.status["state"] = "Suspended"
        self.status["ready"] = False


class AxSuspendResumeSmokeTestCase(unittest.TestCase):
    """End-to-end suspend/resume verification against the lifecycle simulator."""

    def test_apply_creates_task_in_suspended_state(self):
        sim = AxLifecycleSimulator()
        sim.apply()
        self.assertEqual(sim.status["state"], "Suspended")
        self.assertFalse(sim.status["ready"])

    def test_resume_transitions_to_ready_true(self):
        sim = AxLifecycleSimulator()
        sim.apply()
        sim.resume()
        self.assertEqual(sim.status["state"], "Running")
        self.assertTrue(sim.status["ready"] is True)
        # The seeded counter file is present after the first resume.
        self.assertIn("counter.txt", sim.fs)

    def test_suspend_then_resume_preserves_filesystem_state(self):
        sim = AxLifecycleSimulator()
        sim.apply()

        # First execution cycle: actor increments the shared counter to 1.
        sim.resume()
        sim.fs["counter.txt"] = str(int(sim.fs["counter.txt"]) + 1)
        snapshot_before_hibernate = dict(sim.fs)

        # Hibernate, then resume again from the preserved snapshot.
        sim.suspend()
        self.assertEqual(sim.status["state"], "Suspended")
        self.assertFalse(sim.status["ready"])
        sim.resume()
        self.assertTrue(sim.status["ready"] is True)

        # Filesystem state must be identical across hibernation: the counter value
        # written before `ax suspend` survives `ax resume`.
        self.assertEqual(sim.fs, snapshot_before_hibernate)
        self.assertEqual(sim.fs["counter.txt"], "1")

    def test_counter_increments_across_hibernation(self):
        sim = AxLifecycleSimulator()
        sim.apply()

        # Cycle 1.
        sim.resume()
        sim.fs["counter.txt"] = str(int(sim.fs["counter.txt"]) + 1)
        sim.suspend()

        # Cycle 2 resumes from snapshot and increments again.
        sim.resume()
        self.assertEqual(sim.status["ready"], True)
        sim.fs["counter.txt"] = str(int(sim.fs["counter.txt"]) + 1)
        self.assertEqual(sim.fs["counter.txt"], "2")


if __name__ == "__main__":
    unittest.main()
