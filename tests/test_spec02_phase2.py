#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-002 Phase 2: declarative AX Workspace & Gateway templates.

These tests are self-contained and deterministic: they parse the two manifests with
PyYAML and assert the spec-mandated pre-wiring (Git checkout, AGENTS.md, Hermes
skill packages) and strict default-deny egress allowlists with Secret-backed header
injection — all without a live cluster or AX control plane.
"""
import os
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(REPO, "manifests", "base")


def load_docs(rel_path):
    """Load all YAML documents from a manifests/base/ template."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    path = os.path.join(BASE, rel_path)
    with open(path) as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


def find_doc(docs, kind, name=None):
    for d in docs:
        meta = d.get("metadata", {})
        if d.get("kind") == kind and (name is None or meta.get("name") == name):
            return d
    raise AssertionError(f"no {kind} doc found")


def gateway_hosts(docs, kind="Gateway"):
    gw = find_doc(docs, kind)
    hosts = []
    for rule in gw["spec"]["egress"]:
        if "https" in rule:
            hosts.extend(rule["https"].get("hostnames", []))
        if "tlsPassthrough" in rule:
            hosts.extend(rule["tlsPassthrough"].get("hostnames", []))
    return hosts


class WorkspaceManifestTestCase(unittest.TestCase):
    """manifests/base/workspace-hermes-pantheon.yaml — ax.io/v1alpha1 Workspace."""

    def test_manifest_exists(self):
        self.assertTrue(
            os.path.isfile(os.path.join(BASE, "workspace-hermes-pantheon.yaml"))
        )

    def test_kind_and_api_version(self):
        docs = load_docs("workspace-hermes-pantheon.yaml")
        ws = find_doc(docs, "Workspace", "hermes-pantheon")
        self.assertEqual(ws["apiVersion"], "ax.io/v1alpha1")

    def test_prewires_git_repo_checkout(self):
        docs = load_docs("workspace-hermes-pantheon.yaml")
        ws = find_doc(docs, "Workspace", "hermes-pantheon")
        git = ws["spec"]["setup"]["git"]
        self.assertTrue(isinstance(git, list) and len(git) >= 1)
        entry = git[0]
        # A target repo checkout must name a repo and a ref.
        self.assertIn("repo", entry)
        self.assertIn("ref", entry)

    def test_agents_md_instructions_present(self):
        docs = load_docs("workspace-hermes-pantheon.yaml")
        ws = find_doc(docs, "Workspace", "hermes-pantheon")
        files = ws["spec"]["setup"].get("files", [])
        agents = [f for f in files if f.get("path") == "AGENTS.md"]
        self.assertTrue(agents, "workspace must pre-wire an AGENTS.md instruction file")
        # The instructions must carry the zero-secret contract.
        self.assertIn("credentials", agents[0]["content"])

    def test_hermes_skill_packages_wired(self):
        docs = load_docs("workspace-hermes-pantheon.yaml")
        ws = find_doc(docs, "Workspace", "hermes-pantheon")
        skills = ws["spec"]["setup"].get("skills", {})
        registries = skills.get("registries", [])
        self.assertTrue(registries, "workspace must wire Hermes skill registries")
        # Skills must be materialized to a deterministic path (default /.agents/skills).
        self.assertEqual(skills.get("path"), "/.agents/skills")

    def test_zero_secret_contract_in_manifest(self):
        with open(os.path.join(BASE, "workspace-hermes-pantheon.yaml")) as fh:
            raw = fh.read()
        for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
            self.assertNotIn(secret, raw)


class GatewayManifestTestCase(unittest.TestCase):
    """manifests/base/gateway-hermes-egress.yaml — ax.io/v1alpha1 Gateway."""

    def test_manifest_exists(self):
        self.assertTrue(
            os.path.isfile(os.path.join(BASE, "gateway-hermes-egress.yaml"))
        )

    def test_kind_and_api_version(self):
        docs = load_docs("gateway-hermes-egress.yaml")
        gw = find_doc(docs, "Gateway", "hermes-egress")
        self.assertEqual(gw["apiVersion"], "ax.io/v1alpha1")

    def test_default_deny_no_wildcard_hosts(self):
        docs = load_docs("gateway-hermes-egress.yaml")
        hosts = gateway_hosts(docs)
        self.assertTrue(hosts, "gateway must define a non-empty host allowlist")
        # Default-deny: no catch-all wildcard entries are permitted.
        for h in hosts:
            self.assertNotEqual(h, "*", f"wildcard host not allowed: {h!r}")

    def test_llm_endpoint_in_allowlist(self):
        docs = load_docs("gateway-hermes-egress.yaml")
        hosts = gateway_hosts(docs)
        # Spec 02 §2 names the llm-d Gateway InferenceExtension endpoint.
        self.assertIn("llm-d-gateway.inference.svc.cluster.local", hosts)

    def test_git_remote_in_allowlist(self):
        docs = load_docs("gateway-hermes-egress.yaml")
        hosts = gateway_hosts(docs)
        self.assertIn("api.github.com", hosts)

    def test_secret_backed_header_injection(self):
        docs = load_docs("gateway-hermes-egress.yaml")
        gw = find_doc(docs, "Gateway", "hermes-egress")
        uris = []
        for rule in gw["spec"]["egress"]:
            effects = rule.get("https", {}).get("effects", {})
            for rh in effects.get("replaceHeaders", []):
                self.assertIn("header", rh)
                uri = rh.get("credentialUri")
                if uri:
                    uris.append(uri)
        # Header injection must be Secret-backed via the k8s.io credential provider,
        # so secrets never enter the actor's kernel boundary.
        self.assertTrue(uris, "gateway must inject at least one Secret-backed header")
        for uri in uris:
            self.assertTrue(
                uri.startswith("ate-secret://k8s.io/"),
                f"credentialUri must use the k8s.io provider: {uri!r}",
            )


if __name__ == "__main__":
    unittest.main()
