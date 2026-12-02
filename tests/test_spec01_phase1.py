#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-001 Phase 1: cluster bootstrap/teardown scripts.

These tests are self-contained and deterministic: they exercise argument parsing,
dry-run output, and the JSON preflight report without requiring a live k3d/kind
cluster or Docker daemon.
"""
import json
import os
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, "scripts")


def run_script(name, *args):
    """Run a scripts/ helper with the given args; return (rc, stdout, stderr)."""
    proc = subprocess.run(
        [os.path.join(SCRIPTS, name), *args],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    return proc.returncode, proc.stdout, proc.stderr


class ScriptPresenceTestCase(unittest.TestCase):
    def test_required_scripts_exist_and_executable(self):
        for script in ("cluster_up.sh", "cluster_down.sh", "preflight_check.sh"):
            path = os.path.join(SCRIPTS, script)
            self.assertTrue(os.path.isfile(path), f"{script} missing")
            self.assertTrue(
                os.access(path, os.X_OK), f"{script} not executable"
            )


class ClusterUpTestCase(unittest.TestCase):
    def test_default_provider_is_k3d_and_name_hermes_ax_dev(self):
        rc, out, _ = run_script("cluster_up.sh", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("Provider=k3d name=hermes-ax-dev", out)

    def test_explicit_kind_provider_and_custom_name(self):
        rc, out, _ = run_script(
            "cluster_up.sh", "--provider", "kind", "--name", "my-cluster", "--dry-run"
        )
        self.assertEqual(rc, 0)
        self.assertIn("Provider=kind name=my-cluster", out)

    def test_registry_port_flag_is_honoured(self):
        rc, out, _ = run_script(
            "cluster_up.sh", "--registry-port", "5001", "--dry-run"
        )
        self.assertEqual(rc, 0)
        self.assertIn("registry=localhost:5001", out)

    def test_invalid_provider_rejected(self):
        rc, _, err = run_script("cluster_up.sh", "--provider", "bogus")
        self.assertNotEqual(rc, 0)
        self.assertIn("must be 'k3d' or 'kind'", err)

    def test_k3d_registry_address(self):
        rc, out, _ = run_script("cluster_up.sh", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn(
            "hermes-ax-dev-registry.localhost:5000",
            out,
            "k3d registry address should be <name>-registry.localhost:<port>",
        )


class ClusterDownTestCase(unittest.TestCase):
    def test_default_provider_is_k3d_and_name_hermes_ax_dev(self):
        rc, out, _ = run_script("cluster_down.sh", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("Provider=k3d name=hermes-ax-dev", out)

    def test_invalid_provider_rejected(self):
        rc, _, err = run_script("cluster_down.sh", "--provider", "nope")
        self.assertNotEqual(rc, 0)
        self.assertIn("must be 'k3d' or 'kind'", err)


class PreflightCheckTestCase(unittest.TestCase):
    def test_json_output_is_valid_and_includes_provider(self):
        rc, out, _ = run_script("preflight_check.sh", "--json")
        payload = json.loads(out)
        self.assertEqual(payload["provider"], "k3d")

    def test_json_lists_all_required_tool_keys(self):
        _, out, _ = run_script("preflight_check.sh", "--json")
        payload = json.loads(out)
        for key in ("docker", "kubectl", "helm", "k3d"):
            self.assertIn(key, payload)

    def test_json_includes_neighbor_table_keys(self):
        _, out, _ = run_script("preflight_check.sh", "--json")
        payload = json.loads(out)
        for key in (
            "net.ipv4.neigh.default.gc_thresh1",
            "net.ipv4.neigh.default.gc_thresh2",
            "net.ipv4.neigh.default.gc_thresh3",
        ):
            self.assertIn(key, payload)

    def test_missing_tool_yields_nonzero_exit(self):
        # helm is not installed in the reference environment; a missing required
        # CLI must fail preflight with exit code 1.
        rc, _, err = run_script("preflight_check.sh", "--json")
        self.assertEqual(rc, 1)
        self.assertIn("Missing required tools", err)

    def test_kind_provider_reports_kind_tool(self):
        _, out, _ = run_script("preflight_check.sh", "--provider", "kind", "--json")
        payload = json.loads(out)
        self.assertEqual(payload["provider"], "kind")
        self.assertIn("kind", payload)


if __name__ == "__main__":
    unittest.main()
