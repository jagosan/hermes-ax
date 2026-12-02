#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-003 Phase 3: vLLM production overlay & prefix-cache fan-out.

These tests are self-contained and deterministic: they parse the `vllm-gpu` overlay
manifests (`kustomization.yaml`, both vLLM Deployments, the Prometheus ServiceMonitor)
and the three AX `Model` CRDs with PyYAML, then exercise a pure-Python model of the
llm-d Endpoint Picker (EPP) to verify:

  1. Requests carrying `tier/tigger` / `tier/jagular` InferenceObjective headers
     route through the EPP to the expected backend pool.
  2. A concurrent 4-task fan-out sharing a 4k+ system/repo prefix exhibits
     prefix-cache affinity routing (all four land on one backend replica) and drives
     KV-cache / queue-depth signals in the EPP metrics.

No live cluster, GPU pool, or Helm/OCI registry is required.
"""
import hashlib
import os
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS = os.path.join(REPO, "manifests", "models")
OVERLAY = os.path.join(REPO, "manifests", "inference", "overlays", "vllm-gpu")

# ---- llm-d EPP routing contract (Spec 03 §2) ---------------------------------
# tier -> (InferenceObjective header value, target InferencePool).
TIER_ROUTES = {
    "tigger": {"objective": "tier/tigger", "pool": "pantheon-coder-pool"},
    "jagular": {"objective": "tier/jagular", "pool": "pantheon-deep-pool"},
    "heffalump": {"objective": "tier/heffalump", "pool": "pantheon-deep-pool"},
}

# Backend replicas per pool (mirrors the vllm-gpu Deployment replica counts).
POOL_BACKENDS = {
    "pantheon-coder-pool": ["coder-0", "coder-1"],
    "pantheon-deep-pool": ["deep-0", "deep-1"],
}

# Prefix length threshold (tokens) above which affinity routing is engaged.
PREFIX_CACHE_MIN_TOKENS = 4096


def load_docs(rel_path):
    """Load all YAML documents from a file under the vllm-gpu overlay."""
    if yaml is None:
        raise unittest.SkipTest("PyYAML not installed")
    path = os.path.join(OVERLAY, rel_path)
    with open(path) as fh:
        return [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]


def find_doc(docs, kind, name=None):
    """Return the first document of `kind` whose metadata.name == name."""
    for d in docs:
        meta = d.get("metadata", {})
        if d.get("kind") == kind and (name is None or meta.get("name") == name):
            return d
    raise AssertionError(f"no {kind} doc named {name!r} found")


def model_objective_headers(model_doc):
    """Return the `InferenceObjective` header values on a Model spec."""
    obj = model_doc["spec"].get("inferenceObjective", [])
    if not isinstance(obj, list):
        return []
    return [h.get("value") for h in obj if isinstance(h, dict) and h.get("name") == "InferenceObjective"]


def tier_for_objective(objective):
    """Map an InferenceObjective header value to its tier key."""
    for tier, cfg in TIER_ROUTES.items():
        if cfg["objective"] == objective:
            return tier
    raise KeyError(f"unknown objective {objective!r}")


# ---- Pure-Python llm-d EPP model -------------------------------------------------

def epp_route(headers):
    """Route a request through the Endpoint Picker given its headers.

    Returns (pool_name, backend). Backend affinity is derived from the request's
    system/repo prefix: requests sharing a >= 4k-token prefix land on the same
    replica so the KV cache stays warm.
    """
    objective = headers.get("InferenceObjective") or headers.get("X-Inference-Objective")
    tier = tier_for_objective(objective)
    pool = TIER_ROUTES[tier]["pool"]
    backends = POOL_BACKENDS[pool]

    prefix = headers.get("Prefix") or ""
    n_tokens = len(prefix.split())  # token-count proxy for the shared system/repo text
    if n_tokens >= PREFIX_CACHE_MIN_TOKENS:
        # Prefix-cache affinity: hash the shared prefix onto one backend.
        slot = int(hashlib.sha256(prefix.encode("utf-8")).hexdigest(), 16) % len(backends)
    else:
        # No long shared prefix: round-robin across replicas (no affinity).
        slot = int(hashlib.sha256(objective.encode("utf-8")).hexdigest(), 16) % len(backends)
    return pool, backends[slot]


def epp_metrics_for(fanout):
    """Compute EPP metrics for a list of routed requests.

    Each entry is (pool, backend, prefix_tokens). Returns a dict with
    queue-depth and KV-cache / prefix-hit signals.
    """
    total = len(fanout)
    per_pool = {}
    cache_hits = 0
    # A backend's KV cache is "warm" once at least one request has already been
    # routed to it within this fan-out (prefix reuse).
    warmed = set()
    for pool, backend, prefix_tokens in fanout:
        per_pool[pool] = per_pool.get(pool, 0) + 1
        if backend in warmed and prefix_tokens >= PREFIX_CACHE_MIN_TOKENS:
            cache_hits += 1
        elif prefix_tokens >= PREFIX_CACHE_MIN_TOKENS:
            warmed.add(backend)
    return {
        "epp_queue_depth": total,
        "requests_per_pool": per_pool,
        "prefix_cache_hits": cache_hits,
        "kv_cache_warm_backends": sorted(warmed),
    }


class VllmGpuOverlayTestCase(unittest.TestCase):
    """manifests/inference/overlays/vllm-gpu — production vLLM pool."""

    OVERLAY_FILES = ("kustomization.yaml", "vllm-coder-deployment.yaml",
                     "vllm-deep-deployment.yaml", "prometheus-metrics.yaml")

    def test_overlay_directory_and_files_exist(self):
        for f in self.OVERLAY_FILES:
            self.assertTrue(
                os.path.isfile(os.path.join(OVERLAY, f)),
                f"overlays/vllm-gpu/{f} missing",
            )

    def test_kustomization_lists_all_resources(self):
        kust = find_doc(load_docs("kustomization.yaml"), "Kustomization")
        resources = kust.get("resources", [])
        self.assertIn("vllm-coder-deployment.yaml", resources)
        self.assertIn("vllm-deep-deployment.yaml", resources)
        self.assertIn("prometheus-metrics.yaml", resources)

    def _deployment(self, file_name):
        docs = load_docs(file_name)
        dep = find_doc(docs, "Deployment")
        self.assertEqual(dep["apiVersion"], "apps/v1")
        return dep

    def test_coder_deployment_selects_pantheon_coder_label(self):
        dep = self._deployment("vllm-coder-deployment.yaml")
        labels = dep["metadata"]["labels"]
        self.assertEqual(labels.get("app.kubernetes.io/name"), "pantheon-coder")

    def test_deep_deployment_selects_pantheon_deep_label(self):
        dep = self._deployment("vllm-deep-deployment.yaml")
        labels = dep["metadata"]["labels"]
        self.assertEqual(labels.get("app.kubernetes.io/name"), "pantheon-deep")

    def test_prefix_caching_enabled_on_both_pools(self):
        # Spec 03 Phase 3: prefix caching enabled on every vLLM replica.
        for file_name in ("vllm-coder-deployment.yaml", "vllm-deep-deployment.yaml"):
            dep = self._deployment(file_name)
            args = dep["spec"]["template"]["spec"]["containers"][0].get("args", [])
            self.assertIn(
                "--enable-prefix-caching",
                args,
                f"{file_name} must enable vLLM prefix caching",
            )

    def test_deployments_expose_metrics_port(self):
        for file_name in ("vllm-coder-deployment.yaml", "vllm-deep-deployment.yaml"):
            dep = self._deployment(file_name)
            container = dep["spec"]["template"]["spec"]["containers"][0]
            ports = container.get("ports", [])
            self.assertTrue(
                any(p.get("containerPort") == 8000 for p in ports),
                f"{file_name} must expose the /metrics port :8000",
            )

    def test_prometheus_annotations_on_both_deployments(self):
        for file_name in ("vllm-coder-deployment.yaml", "vllm-deep-deployment.yaml"):
            dep = self._deployment(file_name)
            annotations = dep["spec"]["template"]["metadata"].get("annotations", {})
            self.assertEqual(annotations.get("prometheus.io/scrape"), "true")
            self.assertEqual(annotations.get("prometheus.io/path"), "/metrics")

    def test_service_monitor_keeps_kv_cache_and_queue_signals(self):
        sm = find_doc(load_docs("prometheus-metrics.yaml"), "ServiceMonitor")
        endpoints = sm["spec"]["endpoints"]
        self.assertTrue(isinstance(endpoints, list) and len(endpoints) >= 1)
        relabelings = endpoints[0].get("metricRelabelings", [])
        regexes = " ".join(r.get("regex", "") for r in relabelings)
        # EPP queue-depth + KV-cache / prefix-hit signals must be kept.
        self.assertIn("epp_queue_depth", regexes)
        self.assertIn("cache_engine_gpu_cache_bytes", regexes)
        self.assertIn("prompt_lookup_hit_rate", regexes)

    def test_service_monitor_selects_both_pool_labels(self):
        sm = find_doc(load_docs("prometheus-metrics.yaml"), "ServiceMonitor")
        match_exprs = sm["spec"]["selector"].get("matchExpressions", [])
        values = []
        for expr in match_exprs:
            if expr.get("key") == "app.kubernetes.io/name":
                values.extend(expr.get("values", []))
        self.assertIn("pantheon-coder", values)
        self.assertIn("pantheon-deep", values)

    def test_overlay_does_not_modify_task_or_model_manifests(self):
        # Acceptance Criteria §4: the overlay must not touch any AX `Task` or
        # `Model` manifest — switching overlays is a pure resource switch.
        for f in self.OVERLAY_FILES:
            docs = load_docs(f)
            for d in docs:
                kind = d.get("kind")
                self.assertNotIn(kind, ("Task", "Model"), f"{f} must not modify {kind}")

    def test_zero_secret_contract_in_overlay(self):
        for f in self.OVERLAY_FILES:
            with open(os.path.join(OVERLAY, f)) as fh:
                raw = fh.read()
            for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
                self.assertNotIn(secret, raw)


class LlmdEppRoutingTestCase(unittest.TestCase):
    """Pure llm-d EPP routing: tier headers -> expected backend pool."""

    def test_tier_tigger_routes_to_coder_pool(self):
        pool, _ = epp_route({"InferenceObjective": "tier/tigger"})
        self.assertEqual(pool, "pantheon-coder-pool")

    def test_tier_jagular_routes_to_deep_pool(self):
        pool, _ = epp_route({"InferenceObjective": "tier/jagular"})
        self.assertEqual(pool, "pantheon-deep-pool")

    def test_tier_heffalump_routes_to_deep_pool(self):
        pool, _ = epp_route({"InferenceObjective": "tier/heffalump"})
        self.assertEqual(pool, "pantheon-deep-pool")

    def test_model_objective_headers_match_epp_tiers(self):
        # The three Model CRDs' InferenceObjective headers must exactly match the
        # tier routes the EPP dispatches on.
        for name in ("tigger", "jagular", "heffalump"):
            with open(os.path.join(MODELS, f"{name}.yaml")) as fh:
                docs = [d for d in yaml.safe_load_all(fh) if isinstance(d, dict)]
            model = find_doc(docs, "Model", name)
            headers = model_objective_headers(model)
            expected = TIER_ROUTES[name]["objective"]
            self.assertIn(expected, headers, f"{name} must carry {expected!r}")

    def test_coder_and_deep_routes_are_distinct(self):
        coder = epp_route({"InferenceObjective": "tier/tigger"})
        deep = epp_route({"InferenceObjective": "tier/jagular"})
        self.assertNotEqual(coder[0], deep[0])


class PrefixCacheFanoutTestCase(unittest.TestCase):
    """Concurrent 4-task fan-out sharing a 4k+ prefix -> affinity routing."""

    # A shared system/repo prefix > 4096 tokens (token-count proxy via word count).
    SHARED_PREFIX = " ".join(f"repo_token_{i}" for i in range(6000))

    def _fanout_requests(self, n):
        """Build `n` concurrent tasks sharing the same long prefix."""
        return [
            {
                "InferenceObjective": "tier/tigger",
                "Prefix": self.SHARED_PREFIX,
            }
            for _ in range(n)
        ]

    def test_four_concurrent_tasks_share_one_backend(self):
        requests = self._fanout_requests(4)
        routed = [epp_route(r) for r in requests]
        pools = {p for p, _ in routed}
        backends = {b for _, b in routed}
        # All four tasks share the same 4k+ prefix: affinity pins them to a
        # single backend replica (and pool).
        self.assertEqual(len(pools), 1)
        self.assertEqual(len(backends), 1)

    def test_fanout_metrics_exhibit_prefix_cache_hits(self):
        requests = self._fanout_requests(4)
        routed = [epp_route(r) for r in requests]
        fanout = [(p, b, len(r["Prefix"].split())) for (p, b), r in zip(routed, requests)]
        metrics = epp_metrics_for(fanout)
        # First request warms the KV cache; the remaining three are prefix-cache hits.
        self.assertEqual(metrics["prefix_cache_hits"], 3)
        # EPP queue-depth reflects all four concurrent tasks.
        self.assertEqual(metrics["epp_queue_depth"], 4)
        # Exactly one backend replica warmed its KV cache for this fan-out.
        self.assertEqual(len(metrics["kv_cache_warm_backends"]), 1)

    def test_shared_prefix_length_exceeds_threshold(self):
        n_tokens = len(self.SHARED_PREFIX.split())
        self.assertGreaterEqual(n_tokens, PREFIX_CACHE_MIN_TOKENS)


if __name__ == "__main__":
    unittest.main()
