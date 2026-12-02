#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-003 Phase 1: Gateway API Inference Extension & llm-d EPP.

These tests are self-contained and deterministic: they parse the inference namespace,
the two `InferencePool` manifests with PyYAML, and exercise `install_llmd.sh`
via --dry-run — all without a live cluster, GPU pool, or Helm/OCI registry.
"""
import os
import subprocess
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INFERENCE = os.path.join(REPO, "manifests", "inference")
SCRIPTS = os.path.join(REPO, "scripts")


def run_script(name, *args):
    proc = subprocess.run(
        [os.path.join(SCRIPTS, name), *args],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    return proc.returncode, proc.stdout, proc.stderr


def load_docs(rel_path):
    """Load all YAML documents from a manifests/inference/ file."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    path = os.path.join(INFERENCE, rel_path)
    with open(path) as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


def find_doc(docs, kind, name):
    """Return the first document of `kind` whose metadata.name == name."""
    for d in docs:
        meta = d.get("metadata", {})
        if d.get("kind") == kind and meta.get("name") == name:
            return d
    raise AssertionError(f"no {kind} doc named {name!r} found")


class NamespaceManifestTestCase(unittest.TestCase):
    """manifests/inference/namespace.yaml — dedicated inference namespace."""

    def test_manifest_exists(self):
        self.assertTrue(
            os.path.isfile(os.path.join(INFERENCE, "namespace.yaml")),
            "manifests/inference/namespace.yaml missing",
        )

    def test_kind_and_name(self):
        docs = load_docs("namespace.yaml")
        ns = find_doc(docs, "Namespace", "inference")
        self.assertEqual(ns["apiVersion"], "v1")


class InferencePoolManifestTestCase(unittest.TestCase):
    """manifests/inference/*-pool.yaml — Gateway API Inference Extension pools."""

    def test_both_pools_exist(self):
        for name in ("pantheon-coder-pool", "pantheon-deep-pool"):
            self.assertTrue(
                os.path.isfile(os.path.join(INFERENCE, f"{name}.yaml")),
                f"{name}.yaml missing",
            )

    def _pool(self, name):
        docs = load_docs(f"{name}.yaml")
        pool = find_doc(docs, "InferencePool", name)
        self.assertEqual(pool["apiVersion"], "inference.networking.k8s.io/v1")
        return pool

    def test_pools_select_distinct_backend_labels(self):
        coder_label = self._pool("pantheon-coder-pool")["spec"]["selector"][
            "matchLabels"
        ]
        deep_label = self._pool("pantheon-deep-pool")["spec"]["selector"][
            "matchLabels"
        ]
        # The two pools must not select the same backend pods.
        self.assertNotEqual(coder_label, deep_label)

    def test_each_pool_exposes_a_target_port(self):
        for name in ("pantheon-coder-pool", "pantheon-deep-pool"):
            pool = self._pool(name)
            ports = pool["spec"]["targetPorts"]
            self.assertTrue(isinstance(ports, list) and len(ports) >= 1)
            self.assertTrue(all("number" in p for p in ports))

    def test_endpoint_picker_ref_targets_llmd_epp_on_grpc_9002(self):
        # Spec 03 §2: the llm-d Endpoint Picker is served on gRPC :9002.
        for name in ("pantheon-coder-pool", "pantheon-deep-pool"):
            pool = self._pool(name)
            ref = pool["spec"]["endpointPickerRef"]
            self.assertEqual(ref["name"], "llm-d-router-gateway-epp")
            self.assertEqual(ref["port"], 9002)

    def test_zero_secret_contract_in_pools(self):
        for name in ("pantheon-coder-pool", "pantheon-deep-pool"):
            with open(os.path.join(INFERENCE, f"{name}.yaml")) as fh:
                raw = fh.read()
            for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
                self.assertNotIn(secret, raw)


class InstallLlmdTestCase(unittest.TestCase):
    """scripts/install_llmd.sh — installs CRDs, namespace, pools & router chart."""

    def test_script_exists_and_executable(self):
        path = os.path.join(SCRIPTS, "install_llmd.sh")
        self.assertTrue(os.path.isfile(path), "install_llmd.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "install_llmd.sh not executable")

    def _run(self, *args):
        return run_script("install_llmd.sh", *args)

    def test_dry_run_exits_zero(self):
        rc, _, err = self._run("--dry-run")
        self.assertEqual(rc, 0, f"stderr: {err}")

    def test_installs_inference_namespace_and_pools(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("namespace.yaml", out)
        for pool in ("pantheon-coder-pool", "pantheon-deep-pool"):
            self.assertIn(f"{pool}.yaml", out)

    def test_installs_gateway_and_inference_crds(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("standard-install.yaml", out)
        self.assertIn("inferencepools.inference.networking.k8s.io", out)

    def test_installs_llmd_router_crds(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        for crd in ("inferenceobjectives", "inferencemodelrewrites"):
            self.assertIn(f"llm-d.ai_{crd}.yaml", out)

    def test_deploys_router_gateway_chart_with_epp_on_9002(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("oci://ghcr.io/llm-d/charts/llm-d-router-gateway", out)
        self.assertIn("helm upgrade --install llm-d-router-gateway", out)
        self.assertIn("router.epp.grpcPort=9002", out)

    def test_unknown_argument_rejected(self):
        rc, _, err = self._run("--bogus")
        self.assertNotEqual(rc, 0)
        self.assertIn("unknown argument", err)


if __name__ == "__main__":
    unittest.main()
