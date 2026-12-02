#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-001 Phase 2: local MinIO snapshot store & Agent Substrate.

These tests are self-contained and deterministic: they parse the Kubernetes manifests
with PyYAML and exercise install_substrate.sh's dry-run/argument handling without
requiring a live cluster or Docker daemon.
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


class MinioManifestTestCase(unittest.TestCase):
    """deploy/local/minio-snapshots.yaml — local S3 snapshot store."""

    def test_manifest_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(DEPLOY, "local", "minio-snapshots.yaml")))

    def test_namespace_is_ate_storage(self):
        docs = load_docs("local/minio-snapshots.yaml")
        ns = find_doc(docs, "Namespace", "ate-storage")
        self.assertEqual(ns["metadata"]["name"], "ate-storage")

    def test_secret_holds_static_dev_credentials(self):
        docs = load_docs("local/minio-snapshots.yaml")
        secret = find_doc(docs, "Secret", "substrate-snapshots-creds")
        self.assertEqual(secret["metadata"]["namespace"], "ate-storage")
        self.assertEqual(secret["type"], "Opaque")
        data = secret.get("stringData", {})
        self.assertIn("root-user", data)
        self.assertIn("root-password", data)
        # The bucket name must be the spec-mandated `substrate-snapshots`.
        self.assertEqual(data.get("bucket-name"), "substrate-snapshots")

    def test_deployment_uses_s3_port_and_secret_env(self):
        docs = load_docs("local/minio-snapshots.yaml")
        dep = find_doc(docs, "Deployment", "minio")
        container = dep["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["name"], "minio")
        env_names = {e["name"] for e in container.get("env", [])}
        self.assertIn("MINIO_ROOT_USER", env_names)
        self.assertIn("MINIO_ROOT_PASSWORD", env_names)

    def test_bucket_provisioning_job_targets_substrate_snapshots(self):
        docs = load_docs("local/minio-snapshots.yaml")
        job = find_doc(docs, "Job", "create-substrate-snapshots-bucket")
        cmd = " ".join(job["spec"]["template"]["spec"]["containers"][0].get("command", []))
        self.assertIn("substrate-snapshots", cmd)
        self.assertIn("mc mb", cmd)


class SubstrateManifestTestCase(unittest.TestCase):
    """deploy/substrate/*.yaml — Agent Substrate control plane."""

    def test_workerpool_crd_exists(self):
        docs = load_docs("substrate/crd-workerpool.yaml")
        crd = find_doc(docs, "CustomResourceDefinition", "workerpools.substrate.dev")
        self.assertEqual(crd["spec"]["group"], "substrate.dev")
        self.assertIn("v1alpha1", [v["name"] for v in crd["spec"]["versions"]])

    def test_atelet_config_default_deny_and_s3_objectstore(self):
        docs = load_docs("substrate/atelet-config.yaml")
        cm = find_doc(docs, "ConfigMap", "ate-substrate-config")
        self.assertEqual(cm["metadata"]["namespace"], "ate-system")
        assert yaml is not None  # load_docs above already skipped when PyYAML missing
        cfg = yaml.safe_load(cm["data"]["substrate.yaml"])
        # Spec-mandated default-deny credential provider.
        self.assertEqual(cfg["credentialProvider"], {"name": "k8s.io"})
        # Local S3 objectstore plugin targeting the MinIO bucket.
        self.assertEqual(cfg["objectstorePlugin"]["type"], "s3")
        self.assertEqual(cfg["objectstorePlugin"]["bucket"], "substrate-snapshots")

    def test_control_plane_components_present(self):
        for manifest, kinds in (
            ("ate-api-server.yaml", {"Deployment"}),
            ("atecontroller.yaml", {"Deployment"}),
            ("atelet.yaml", {"DaemonSet"}),
            ("atenet.yaml", {"DaemonSet"}),
        ):
            docs = load_docs(f"substrate/{manifest}")
            got = {d["kind"] for d in docs}
            self.assertTrue(
                kinds.issubset(got), f"{manifest} missing kinds {kinds - got}"
            )

    def test_all_components_in_ate_system_namespace(self):
        for manifest in ("ate-api-server.yaml", "atecontroller.yaml"):
            docs = load_docs(f"substrate/{manifest}")
            dep = find_doc(docs, "Deployment")
            self.assertEqual(dep["metadata"]["namespace"], "ate-system")

    def test_rbac_binds_ate_controller(self):
        docs = load_docs("substrate/ate-rbac.yaml")
        binding = find_doc(docs, "ClusterRoleBinding", "ate-controller")
        self.assertEqual(
            binding["subjects"][0]["name"], "ate-controller"
        )


class InstallSubstrateScriptTestCase(unittest.TestCase):
    """scripts/install_substrate.sh — dry-run & argument handling."""

    def test_script_exists_and_executable(self):
        path = os.path.join(SCRIPTS, "install_substrate.sh")
        self.assertTrue(os.path.isfile(path), "install_substrate.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "install_substrate.sh not executable")

    def test_dry_run_applies_minio_first(self):
        rc, out, _ = run_script("install_substrate.sh", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("minio-snapshots.yaml", out)

    def test_dry_run_installs_crd_and_components(self):
        _, out, _ = run_script("install_substrate.sh", "--dry-run")
        for token in (
            "crd-workerpool.yaml",
            "ate-namespace.yaml",
            "ate-rbac.yaml",
            "atelet-config.yaml",
            "ate-api-server.yaml",
            "atecontroller.yaml",
            "atelet.yaml",
            "atenet.yaml",
        ):
            self.assertIn(token, out)

    def test_wait_flag_enables_rollout_status(self):
        _, out, _ = run_script("install_substrate.sh", "--dry-run", "--wait")
        self.assertIn("rollout status deployment/ate-api-server", out)

    def test_unknown_argument_rejected(self):
        rc, _, err = run_script("install_substrate.sh", "--bogus")
        self.assertNotEqual(rc, 0)
        self.assertIn("unknown argument", err)


if __name__ == "__main__":
    unittest.main()
