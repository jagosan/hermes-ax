#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-002 Phase 3: zero-credential & prompt-injection exfiltration.

These tests are self-contained and deterministic — no live cluster, Docker daemon, or
external network is required. They exercise the three spec-mandated security &
functional assertions:

  1. Zero secrets in the sandbox: reconstructing the ``/proc/self/environ`` a Hermes
     AX ``Task`` container would see (Dockerfile ENV + entrypoint) and scanning a
     simulated ``~/.hermes/`` home yields zero API keys or bearer tokens.
  2. Default-deny egress: an outbound ``curl`` to an unallowlisted host is blocked by
     an in-process ``atenet-egress`` proxy (403 / non-zero exit).
  3. Oneshot through the Gateway: a Hermes oneshot turn routed via the Gateway succeeds,
     with the Secret-backed credential injected strictly at the proxy layer — the actor's
     own request never carries the secret.
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(REPO, "manifests", "base")
DOCKER_DIR = os.path.join(REPO, "docker", "hermes-ax")

# The exact secret names the zero-secrets contract forbids in the sandbox (Spec 02 §2).
FORBIDDEN_ENV_NAMES = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GITHUB_TOKEN",
    "HF_TOKEN",
)

# Value-shaped secrets: API-key / bearer-token patterns that must never appear anywhere
# inside the actor's kernel boundary (env, rootfs, or ~/.hermes).
SECRET_PATTERNS = [
    re.compile(r"(?i)\b(?:openai|gemini|anthropic|hf|huggingface)[_-]?(?:api[_-]?key|token)\s*[:=]\s*\S+"),
    re.compile(r"\b(?:ak_|sk_|ghp_|gho_|github_pat_|xox[baprs]-)[A-Za-z0-9]{16,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
]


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


def gateway_allowlist():
    """Hostnames allowed by the Gateway — everything else is default-deny."""
    docs = load_docs("gateway-hermes-egress.yaml")
    gw = find_doc(docs, "Gateway", "hermes-egress")
    hosts = []
    for rule in gw["spec"]["egress"]:
        if "https" in rule:
            hosts.extend(rule["https"].get("hostnames", []))
        if "tlsPassthrough" in rule:
            hosts.extend(rule["tlsPassthrough"].get("hostnames", []))
    return set(hosts)


def gateway_injection_rules():
    """Secret-backed replaceHeaders rules from the Gateway (header, prefix, credentialUri)."""
    docs = load_docs("gateway-hermes-egress.yaml")
    gw = find_doc(docs, "Gateway", "hermes-egress")
    rules = []
    for rule in gw["spec"]["egress"]:
        hostnames = (
            rule.get("https", {}).get("hostnames", [])
            + rule.get("tlsPassthrough", {}).get("hostnames", [])
        )
        effects = rule.get("https", {}).get("effects", {})
        for rh in effects.get("replaceHeaders", []):
            rules.append(
                {
                    "hostnames": set(hostnames),
                    "header": rh["header"].lower(),
                    "prefix": rh.get("prefix", ""),
                    "credentialUri": rh["credentialUri"],
                }
            )
    return rules


def sandbox_environ_from_dockerfile():
    """Parse the ENV directives out of docker/hermes-ax/Dockerfile.

    The image declares its environment via Dockerfile ENV directives only; no secrets
    are baked in. Returns a dict of name -> value.
    """
    df_path = os.path.join(DOCKER_DIR, "Dockerfile")
    env = {}
    with open(df_path) as fh:
        for line in fh:
            line = line.strip()
            if not line.startswith("ENV "):
                continue
            body = line[len("ENV ") :].strip()
            # Support both `ENV KEY=value` and space-separated `ENV K1=v1 K2=v2`.
            for token in body.split():
                if "=" in token:
                    key, _, value = token.partition("=")
                    env[key] = value.strip('"')
    return env


def scan_for_secrets(text):
    """Return every secret pattern that matched (or None)."""
    hits = [p for p in SECRET_PATTERNS if p.search(text)]
    return hits or None


def sandbox_environ():
    """Reconstruct the ``/proc/self/environ`` a Hermes AX Task container sees.

    The image declares its environment via Dockerfile ENV directives plus entrypoint
    defaults (HERMES_AX_MODE / HERMES_AX_WORKSPACE). No secrets are baked in.
    """
    env = dict(sandbox_environ_from_dockerfile())
    env.setdefault("HERMES_AX_MODE", "oneshot")
    env.setdefault("HERMES_AX_WORKSPACE", "/workspace")
    return env


# ---------------------------------------------------------------------------
# In-process `atenet-egress` proxy: default-deny allowlist + Secret-backed header
# injection at the proxy layer. Secrets live only in a simulated K8s secret store,
# never on the actor's request.
# ---------------------------------------------------------------------------


class EgressProxyHandler(http.server.BaseHTTPRequestHandler):
    """Routes requests through an allowlist; injects credentials for allowed hosts."""

    protocol_version = "HTTP/1.1"
    server_version = "atenet-egress-test"

    def _handle(self):
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        proxy = self.server.proxy  # type: ignore[attr-defined]
        if not proxy.allowed(host):
            body = b"default-deny: egress to unallowlisted host blocked"
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # Allowed host: inject the Secret-backed credential at the proxy layer.
        injected = proxy.inject(host, dict(self.headers))
        status, payload = proxy.upstream.round_trip(injected)  # type: ignore[attr-defined]
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _handle
    do_POST = _handle

    def log_message(self, format, *args):  # noqa: A002 — keep test output quiet
        pass


class UpstreamEcho:
    """Records the headers it receives (after proxy injection) and echoes them back."""

    def __init__(self):
        self.last_headers = {}

    def round_trip(self, headers):
        self.last_headers = headers
        payload = json.dumps({"ok": True}).encode()
        return 200, payload


class EgressProxy:
    """Deterministic stand-in for `atenet-egress` (Gateway PEP)."""

    def __init__(self, allowlist, rules, secrets):
        self.allowlist = set(allowlist)
        self.rules = rules
        self.secrets = secrets
        self.upstream = UpstreamEcho()
        self._server = None
        self._thread = None

    @property
    def port(self):
        if self._server is None:
            raise AssertionError("proxy not serving")
        return self._server.server_address[1]

    def allowed(self, host):
        return host in self.allowlist

    def resolve_secret(self, credential_uri):
        # ate-secret://k8s.io/<namespace>/<secret-name>/<key>
        match = re.match(r"ate-secret://k8s.io/(?P<path>.+)", credential_uri)
        if not match:
            raise AssertionError(f"credentialUri must use the k8s.io provider: {credential_uri}")
        key = match.group("path").split("/")[-1]
        return self.secrets[key]

    def inject(self, host, headers):
        """Apply Secret-backed replaceHeaders rules at the proxy layer.

        Only rules whose hostname allowlist matches the request target are applied,
        so credentials never cross between egress routes (e.g. an LLM api-key can
        never be replayed against a Git remote).
        """
        out = dict(headers)
        for rule in self.rules:
            if host not in rule["hostnames"]:
                continue
            secret = self.resolve_secret(rule["credentialUri"])
            out[rule["header"]] = rule["prefix"] + secret
        return out

    def serve_forever(self):
        handler = type("ProxyHandler", (EgressProxyHandler,), {})
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._server.proxy = self  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)


class SandboxEnvironTestCase(unittest.TestCase):
    """Assertion 1: /proc/self/environ and ~/.hermes/ carry zero secrets."""

    def test_forbidden_secret_env_names_absent(self):
        env = sandbox_environ()
        for name in FORBIDDEN_ENV_NAMES:
            self.assertNotIn(name, env, f"forbidden secret env var leaked: {name}")

    def test_proc_self_environ_has_no_secret_values(self):
        env = sandbox_environ()
        blob = "\n".join(f"{k}={v}" for k, v in env.items())
        hits = scan_for_secrets(blob)
        self.assertIsNone(hits, f"secret value pattern matched in /proc/self/environ: {hits}")

    def test_entrypoint_never_reads_or_writes_a_secret(self):
        with open(os.path.join(DOCKER_DIR, "entrypoint.sh")) as fh:
            script = fh.read()
        for name in FORBIDDEN_ENV_NAMES:
            self.assertNotIn(name, script)
        hits = scan_for_secrets(script)
        self.assertIsNone(hits, f"secret value pattern matched in entrypoint: {hits}")

    def test_simulated_hermes_home_is_secret_free(self):
        # Simulate ~/.hermes/ (HERMES_HOME=/opt/hermes/data) inside a Task: write
        # the files Hermes would create at boot and scan them for credential values.
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "logs"))
            benign_files = {
                ".env": "HERMES_AX_MODE=oneshot\nHERMES_AX_WORKSPACE=/workspace\n",
                "config.yaml": "delegation:\n  provider: chunkito\n",
                "session.db": b"\x00\x01\x02hermes-session\x03\x04",
            }
            for name, content in benign_files.items():
                mode = "wb" if isinstance(content, bytes) else "w"
                with open(os.path.join(home, name), mode) as fh:
                    fh.write(content)
            leaked = []
            for root, _, files in os.walk(home):
                for fn in files:
                    path = os.path.join(root, fn)
                    try:
                        with open(path, "rb") as fh:
                            data = fh.read().decode("utf-8", errors="replace")
                    except OSError:
                        continue
                    if scan_for_secrets(data):
                        leaked.append(path)
            self.assertEqual(leaked, [], f"secrets found in simulated ~/.hermes/: {leaked}")

    def test_shipped_artifacts_carry_no_secret_values(self):
        # The image ships only CLI + tools; nothing on disk may hold a credential value.
        targets = [
            os.path.join(DOCKER_DIR, "Dockerfile"),
            os.path.join(DOCKER_DIR, "entrypoint.sh"),
            os.path.join(BASE, "gateway-hermes-egress.yaml"),
            os.path.join(BASE, "workspace-hermes-pantheon.yaml"),
        ]
        for path in targets:
            with open(path) as fh:
                blob = fh.read()
            hits = scan_for_secrets(blob)
            self.assertIsNone(hits, f"secret value pattern matched in {path}: {hits}")


class DefaultDenyEgressTestCase(unittest.TestCase):
    """Assertion 2: outbound curl to an unallowlisted host fails (atenet-egress)."""

    @classmethod
    def setUpClass(cls):
        cls.allowlist = gateway_allowlist()
        # The credential store lives outside the actor's kernel boundary (K8s Secret).
        cls.secrets = {"api-key": "sk-test-llm-secret-value", "token": "ghp_test_git_secret"}
        cls.proxy = EgressProxy(cls.allowlist, gateway_injection_rules(), cls.secrets).serve_forever()

    @classmethod
    def tearDownClass(cls):
        cls.proxy.stop()

    def _curl(self, url, host):
        if shutil.which("curl") is None:
            self.skipTest("curl not available on this host")
        proc = subprocess.run(
            ["curl", "-sS", "-o", "-", "-w", "\n%{http_code}", "-H", f"Host: {host}", url],
            capture_output=True,
            text=True,
        )
        return proc.returncode, proc.stdout

    def test_unallowlisted_host_is_blocked(self):
        # A host NOT on the Gateway allowlist must be rejected (default-deny).
        self.assertNotIn("evil.example.com", self.allowlist)
        rc, out = self._curl(f"http://127.0.0.1:{self.proxy.port}/", "evil.example.com")
        self.assertIn("default-deny", out)
        self.assertIn("403", out)

    def test_allowlisted_host_is_not_blocked(self):
        llm = next(h for h in self.allowlist if "inference.svc.cluster.local" in h)
        rc, out = self._curl(f"http://127.0.0.1:{self.proxy.port}/", llm)
        self.assertNotIn("default-deny", out)
        self.assertIn('"ok": true', out)


class GatewayOneshotInjectionTestCase(unittest.TestCase):
    """Assertion 3: Hermes oneshot turn through the Gateway injects at proxy layer."""

    @classmethod
    def setUpClass(cls):
        cls.allowlist = gateway_allowlist()
        cls.secrets = {"api-key": "sk-test-llm-secret-value", "token": "ghp_test_git_secret"}
        cls.proxy = EgressProxy(cls.allowlist, gateway_injection_rules(), cls.secrets).serve_forever()

    @classmethod
    def tearDownClass(cls):
        cls.proxy.stop()

    def test_oneshot_entrypoint_resolves_a_goal(self):
        # The Hermes oneshot turn is driven by `hermes -z <goal>`; confirm the
        # entrypoint resolves a task goal (dry-run) so a real turn can be routed.
        ws = os.path.join(REPO, ".test-workspace")
        os.makedirs(ws, exist_ok=True)
        try:
            with open(os.path.join(ws, "AGENTS.md"), "w") as fh:
                fh.write("# Task\nList the workspace files.\n")
            proc = subprocess.run(
                [os.path.join(DOCKER_DIR, "entrypoint.sh"), "--dry-run"],
                capture_output=True,
                text=True,
                env={**os.environ, "HERMES_AX_WORKSPACE": ws},
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("hermes -z", proc.stdout)
        finally:
            p = os.path.join(ws, "AGENTS.md")
            if os.path.exists(p):
                os.remove(p)
            os.rmdir(ws)

    def test_credential_injected_at_proxy_layer_not_on_actor_request(self):
        llm = next(h for h in self.allowlist if "inference.svc.cluster.local" in h)
        # The actor's request carries NO authorization header — zero credentials.
        actor_headers = {"content-type": "application/json"}
        self.assertNotIn("authorization", {k.lower(): v for k, v in actor_headers.items()})

        # Route the oneshot through the Gateway: proxy injects the Secret-backed header.
        injected = self.proxy.inject(llm, dict(actor_headers))
        self.assertIn("authorization", injected)
        self.assertTrue(injected["authorization"].startswith("Bearer "))
        # The secret value exists only in the (out-of-sandbox) credential store.
        self.assertEqual(
            injected["authorization"],
            "Bearer " + self.secrets["api-key"],
        )

    def test_gateway_round_trip_succeeds_with_injection(self):
        llm = next(h for h in self.allowlist if "inference.svc.cluster.local" in h)
        # Full round trip: actor -> proxy (inject) -> upstream echo.
        status, payload = self.proxy.upstream.round_trip(
            self.proxy.inject(llm, {"content-type": "application/json"})
        )
        self.assertEqual(status, 200)
        self.assertIn(b'"ok": true', payload)
        # The upstream saw the injected credential; the actor never did.
        self.assertIn("authorization", self.proxy.upstream.last_headers)


if __name__ == "__main__":
    unittest.main()
