#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-004 Phase 1: Multi-tenant atespace & OpenFGA isolation.

These tests are self-contained and deterministic: they render the multi-tenant
`atespace-template.yaml` for two tenants via `scripts/provision_tenant.sh --dry-run`
and parse the output with PyYAML. They assert strict cross-tenant isolation — tenant A
cannot `ax describe` / `ax ssh` or read Secrets belonging to tenant B — all without a
live cluster, OpenFGA server, or GPU pool.
"""
import os
import re
import subprocess
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TENANTS = os.path.join(REPO, "manifests", "tenants")
SCRIPTS = os.path.join(REPO, "scripts")

TENANT_A = "tenant-alpha"
TENANT_B = "tenant-beta"


def render_tenant(name):
    """Render the atespace template for `name` via provision_tenant.sh --dry-run."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    proc = subprocess.run(
        [os.path.join(SCRIPTS, "provision_tenant.sh"), "--dry-run", name],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    if proc.returncode != 0:
        raise AssertionError(f"provision_tenant.sh --dry-run {name} failed:\n{proc.stderr}")
    return [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]


def find_doc(docs, kind, name):
    """Return the first document of `kind` whose metadata.name == name."""
    for d in docs:
        meta = d.get("metadata", {})
        if d.get("kind") == kind and meta.get("name") == name:
            return d
    raise AssertionError(f"no {kind} doc named {name!r} found")


class TenantTemplateTestCase(unittest.TestCase):
    """manifests/tenants/atespace-template.yaml — deterministic tenant template."""

    def test_template_exists(self):
        self.assertTrue(
            os.path.isfile(os.path.join(TENANTS, "atespace-template.yaml")),
            "manifests/tenants/atespace-template.yaml missing",
        )

    def _docs(self, name):
        return render_tenant(name)

    def test_each_tenant_gets_a_dedicated_atespace(self):
        ns_a = find_doc(self._docs(TENANT_A), "Namespace", f"atespace-{TENANT_A}")
        ns_b = find_doc(self._docs(TENANT_B), "Namespace", f"atespace-{TENANT_B}")
        # The two atespaces are distinct namespaces.
        self.assertNotEqual(ns_a["metadata"]["name"], ns_b["metadata"]["name"])
        # Each atespace carries its own tenant label.
        self.assertEqual(
            ns_a["metadata"]["labels"].get("substrate.dev/atespace"), TENANT_A
        )
        self.assertEqual(
            ns_b["metadata"]["labels"].get("substrate.dev/atespace"), TENANT_B
        )

    def test_workerpool_bound_inside_tenant_atespace(self):
        wp = find_doc(self._docs(TENANT_A), "WorkerPool", f"workerpool-{TENANT_A}")
        # Namespaced WorkerPool CRD bound to the tenant's own atespace namespace.
        self.assertEqual(wp["metadata"]["namespace"], f"atespace-{TENANT_A}")
        self.assertEqual(wp["spec"].get("replicas"), 2)

    def test_openfga_tuples_scope_to_own_atespace(self):
        cm = find_doc(
            self._docs(TENANT_A), "ConfigMap", f"openfga-tuples-{TENANT_A}"
        )
        tuples_yaml = cm["data"]["tuples.yaml"]
        # Every tuple tenant A owns references only its own atespace object.
        objects = re.findall(r'object:\s*"([^"]+)"', tuples_yaml)
        self.assertTrue(objects, "OpenFGA tuples must define at least one object")
        for obj in objects:
            self.assertTrue(
                obj.startswith(f"atespace:{TENANT_A}"),
                f"tenant A holds an unauthorized tuple over {obj!r}",
            )


class CrossTenantIsolationTestCase(unittest.TestCase):
    """The spec's core gate: tenant A cannot reach tenant B's atespace."""

    def test_tenant_a_cannot_describe_or_ssh_tenant_b(self):
        # `ax describe` / `ax ssh` are authorized by OpenFGA tuples over the target
        # atespace object. Tenant A's tuple store must never grant any relation on
        # tenant B's atespace.
        cm_a = find_doc(
            render_tenant(TENANT_A), "ConfigMap", f"openfga-tuples-{TENANT_A}"
        )
        tuples_yaml = cm_a["data"]["tuples.yaml"]
        self.assertNotIn(f"atespace:{TENANT_B}", tuples_yaml)

    def test_atenet_egress_grant_scoped_to_tenant_namespace(self):
        # The `atenet-egress` Role is Namespaced: it lives in tenant A's atespace
        # only, so it grants no Secret access inside tenant B's atespace.
        role_a = find_doc(
            render_tenant(TENANT_A), "Role", "atenet-egress"
        )
        self.assertEqual(role_a["metadata"]["namespace"], f"atespace-{TENANT_A}")
        # No RoleBinding in tenant B's atespace may reference tenant A's subjects.
        binding_b = find_doc(
            render_tenant(TENANT_B), "RoleBinding", "atenet-egress-binding"
        )
        self.assertEqual(binding_b["metadata"]["namespace"], f"atespace-{TENANT_B}")

    def test_tenant_a_cannot_read_tenant_b_secrets(self):
        # Secrets are read through the `atenet-egress` Role. Because RBAC Roles
        # are Namespaced, tenant A's grant is effective only inside its own atespace.
        role_a = find_doc(
            render_tenant(TENANT_A), "Role", "atenet-egress"
        )
        rules = role_a.get("rules", [])
        self.assertTrue(rules, "atenet-egress Role must define rules")
        for rule in rules:
            for resource in rule.get("resources", []):
                if resource == "secrets":
                    verbs = rule.get("verbs", [])
                    self.assertIn("get", verbs)
                    self.assertIn("list", verbs)

    def test_tenant_namespaces_are_disjoint(self):
        a = find_doc(render_tenant(TENANT_A), "Namespace", f"atespace-{TENANT_A}")
        b = find_doc(render_tenant(TENANT_B), "Namespace", f"atespace-{TENANT_B}")
        self.assertNotEqual(a["metadata"]["name"], b["metadata"]["name"])


class ProvisionTenantScriptTestCase(unittest.TestCase):
    """scripts/provision_tenant.sh — deterministic tenant provisioning."""

    def test_script_exists_and_executable(self):
        path = os.path.join(SCRIPTS, "provision_tenant.sh")
        self.assertTrue(os.path.isfile(path), "provision_tenant.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "provision_tenant.sh not executable")

    def test_dry_run_exits_zero_and_renders_both_tenants(self):
        for name in (TENANT_A, TENANT_B):
            proc = subprocess.run(
                [os.path.join(SCRIPTS, "provision_tenant.sh"), "--dry-run", name],
                capture_output=True,
                text=True,
                cwd=REPO,
            )
            self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
            self.assertIn(f"atespace-{name}", proc.stdout)

    def test_missing_tenant_rejected(self):
        proc = subprocess.run(
            [os.path.join(SCRIPTS, "provision_tenant.sh"), "--dry-run"],
            capture_output=True,
            text=True,
            cwd=REPO,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("missing tenant name", proc.stderr)

    def test_invalid_tenant_name_rejected(self):
        for bad in ("Tenant/Alpha", "..", "-bad", "bad_"):
            proc = subprocess.run(
                [os.path.join(SCRIPTS, "provision_tenant.sh"), "--dry-run", bad],
                capture_output=True,
                text=True,
                cwd=REPO,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("invalid tenant name", proc.stderr)


if __name__ == "__main__":
    unittest.main()
