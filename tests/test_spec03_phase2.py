#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-003 Phase 2: 100-Acre Wood `Model` CRDs & local chunkito bridge.

These tests are self-contained and deterministic: they parse the three AX `Model`
manifests (`manifests/models/{tigger,jagular,heffalump}.yaml`) and the
`local-chunkito` overlay with PyYAML, asserting per-tier `InferenceObjective`
headers against the llm-d Gateway endpoint and the chunkito:11434 EndpointSlice
bridge — all without a live cluster or GPU pool.
"""
import os
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS = os.path.join(REPO, "manifests", "models")
OVERLAY = os.path.join(REPO, "manifests", "inference", "overlays", "local-chunkito")

# llm-d Gateway API InferenceExtension endpoint (see gateway-hermes-egress.yaml).
GATEWAY_ENDPOINT = "http://llm-d-gateway.inference.svc.cluster.local"
# chunkito Tailscale host bridging into the InferencePool at $0 GPU cost.
CHUNKITO_IP = "100.71.183.123"
CHUNKITO_PORT = 11434


def load_docs(rel_path):
    """Load all YAML documents from a file under `base`."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    with open(rel_path) as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


def find_doc(docs, kind, name=None):
    for d in docs:
        meta = d.get("metadata", {})
        if d.get("kind") == kind and (name is None or meta.get("name") == name):
            return d
    raise AssertionError(f"no {kind} doc found")


def model_objective_headers(model_doc):
    """Return the list of `InferenceObjective` header values on a Model spec."""
    obj = model_doc["spec"].get("inferenceObjective", [])
    if not isinstance(obj, list):
        return []
    return [h.get("value") for h in obj if isinstance(h, dict) and h.get("name") == "InferenceObjective"]


class ModelManifestTestCase(unittest.TestCase):
    """manifests/models/*.yaml — ax.io/v1alpha1 Model CRDs."""

    TIERS = {
        "tigger": {"objective": "tier/tigger", "pool": "pantheon-coder-pool"},
        "jagular": {"objective": "tier/jagular", "pool": "pantheon-deep-pool"},
        "heffalump": {"objective": "tier/heffalump", "pool": "pantheon-deep-pool"},
    }

    def test_all_three_model_manifests_exist(self):
        for name in ("tigger", "jagular", "heffalump"):
            self.assertTrue(
                os.path.isfile(os.path.join(MODELS, f"{name}.yaml")),
                f"manifests/models/{name}.yaml missing",
            )

    def _model(self, name):
        docs = load_docs(os.path.join(MODELS, f"{name}.yaml"))
        model = find_doc(docs, "Model", name)
        self.assertEqual(model["apiVersion"], "ax.io/v1alpha1")
        return model

    def test_kind_and_api_version(self):
        for name in self.TIERS:
            self._model(name)

    def test_models_point_to_llmd_gateway_endpoint(self):
        # Spec 03 §2: AX Model manifests point to the llm-d Gateway endpoint.
        for name in self.TIERS:
            model = self._model(name)
            self.assertEqual(
                model["spec"]["endpoint"],
                GATEWAY_ENDPOINT,
                f"{name} must target the llm-d Gateway InferenceExtension",
            )

    def test_per_tier_inference_objective_headers(self):
        # Each tier carries a distinct `InferenceObjective` header value.
        observed = {}
        for name, cfg in self.TIERS.items():
            model = self._model(name)
            headers = model_objective_headers(model)
            self.assertIn(
                cfg["objective"],
                headers,
                f"{name} must carry InferenceObjective={cfg['objective']!r}",
            )
            observed[name] = cfg["objective"]
        # The three tiers are distinct.
        self.assertEqual(len(set(observed.values())), 3)

    def test_tier_routes_to_correct_pool(self):
        for name, cfg in self.TIERS.items():
            model = self._model(name)
            pool_ref = model["spec"].get("poolRef", {})
            self.assertEqual(
                pool_ref.get("name"),
                cfg["pool"],
                f"{name} must route to {cfg['pool']!r}",
            )

    def test_heffalump_references_inference_model_rewrite(self):
        # Spec 03 §2: heffalump (`colossal`) routes via an
        # `InferenceModelRewrite` (llm-d.ai/v1alpha2).
        model = self._model("heffalump")
        rewrite = model["spec"].get("modelRewriteRef", {})
        self.assertEqual(rewrite.get("apiVersion"), "llm-d.ai/v1alpha2")
        self.assertEqual(rewrite.get("kind"), "InferenceModelRewrite")

    def test_zero_secret_contract_in_model_manifests(self):
        for name in self.TIERS:
            with open(os.path.join(MODELS, f"{name}.yaml")) as fh:
                raw = fh.read()
            for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
                self.assertNotIn(secret, raw)


class LocalChunkitoOverlayTestCase(unittest.TestCase):
    """manifests/inference/overlays/local-chunkito — $0 chunkito bridge."""

    def test_overlay_directory_and_kustomization_exist(self):
        kust = os.path.join(OVERLAY, "kustomization.yaml")
        self.assertTrue(os.path.isfile(kust), "local-chunkito/kustomization.yaml missing")

    def test_kustomization_lists_both_pool_bridges(self):
        docs = load_docs(os.path.join(OVERLAY, "kustomization.yaml"))
        kust = find_doc(docs, "Kustomization")
        resources = kust.get("resources", [])
        self.assertIn("chunkito-coder-bridge.yaml", resources)
        self.assertIn("chunkito-deep-bridge.yaml", resources)

    def _bridge(self, file_name):
        docs = load_docs(os.path.join(OVERLAY, file_name))
        svc = find_doc(docs, "Service")
        eps = find_doc(docs, "EndpointSlice")
        return svc, eps

    def test_coder_bridge_selects_pantheon_coder_label(self):
        svc, _ = self._bridge("chunkito-coder-bridge.yaml")
        labels = svc["metadata"]["labels"]
        # The Service must carry the pool's backend label so the InferencePool
        # selector matches it.
        self.assertEqual(labels.get("app.kubernetes.io/name"), "pantheon-coder")

    def test_deep_bridge_selects_pantheon_deep_label(self):
        svc, _ = self._bridge("chunkito-deep-bridge.yaml")
        labels = svc["metadata"]["labels"]
        self.assertEqual(labels.get("app.kubernetes.io/name"), "pantheon-deep")

    def test_bridges_resolve_chunkito_ip_and_port(self):
        # Both bridges must resolve to chunkito:11434 over Tailscale.
        for file_name in ("chunkito-coder-bridge.yaml", "chunkito-deep-bridge.yaml"):
            svc, eps = self._bridge(file_name)
            ports = eps["ports"]
            self.assertTrue(isinstance(ports, list) and len(ports) >= 1)
            self.assertEqual(ports[0]["port"], CHUNKITO_PORT)
            endpoints = eps["endpoints"]
            addresses = [addr for e in endpoints for addr in e.get("addresses", [])]
            self.assertIn(CHUNKITO_IP, addresses)

    def test_overlay_does_not_modify_task_or_model_manifests(self):
        # Phase 2 invariant: the overlay must not touch any AX `Task` or `Model`
        # manifest. No such kinds may appear anywhere in the overlay resources.
        for file_name in ("kustomization.yaml", "chunkito-coder-bridge.yaml", "chunkito-deep-bridge.yaml"):
            docs = load_docs(os.path.join(OVERLAY, file_name))
            for d in docs:
                kind = d.get("kind")
                self.assertNotIn(kind, ("Task", "Model"), f"{file_name} must not modify {kind}")

    def test_zero_secret_contract_in_overlay(self):
        for file_name in ("kustomization.yaml", "chunkito-coder-bridge.yaml", "chunkito-deep-bridge.yaml"):
            with open(os.path.join(OVERLAY, file_name)) as fh:
                raw = fh.read()
            for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
                self.assertNotIn(secret, raw)


if __name__ == "__main__":
    unittest.main()
