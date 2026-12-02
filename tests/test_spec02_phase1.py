#!/usr/bin/env python3
"""Unit tests for SPEC-HAX-002 Phase 1: Hermes AX container image & entrypoint.

These tests are self-contained and deterministic: they parse the multi-stage
Dockerfile, exercise the entrypoint's oneshot/serve dispatch via --dry-run, and
verify build_push_local.sh targets the Spec 01 local OCI registry — all without a
live Docker daemon or cluster.
"""
import os
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKER_DIR = os.path.join(REPO, "docker", "hermes-ax")
SCRIPTS = os.path.join(REPO, "scripts")


def run_script(name, *args, **kwargs):
    env = dict(os.environ)
    env.update(kwargs.pop("env", {}))
    proc = subprocess.run(
        [name, *args],
        capture_output=True,
        text=True,
        cwd=REPO,
        env=env,
        **kwargs,
    )
    return proc.returncode, proc.stdout, proc.stderr


def read(rel_path):
    with open(os.path.join(DOCKER_DIR, rel_path)) as fh:
        return fh.read()


class DockerfileTestCase(unittest.TestCase):
    """docker/hermes-ax/Dockerfile — multi-stage, non-root, hermetic."""

    def test_dockerfile_exists(self):
        self.assertTrue(
            os.path.isfile(os.path.join(DOCKER_DIR, "Dockerfile")),
            "docker/hermes-ax/Dockerfile missing",
        )

    def test_is_multi_stage(self):
        df = read("Dockerfile")
        # Two `FROM` lines: a builder stage and the runtime stage.
        froms = [l for l in df.splitlines() if l.startswith("FROM ")]
        self.assertGreaterEqual(len(froms), 2, "expected at least two build stages")

    def test_builder_stage_installs_hermes_agent(self):
        df = read("Dockerfile")
        self.assertIn("pip install", df)
        self.assertIn("hermes-agent", df)

    def test_runtime_is_python_312_slim(self):
        df = read("Dockerfile")
        self.assertTrue(
            any("python:3.12-slim" in l for l in df.splitlines()),
            "runtime base must be python:3.12-slim",
        )

    def test_non_root_uid_1000(self):
        df = read("Dockerfile")
        self.assertIn("HERMES_UID=1000", df)
        # A useradd/groupadd with the UID and a `USER` directive must exist.
        self.assertIn("useradd -m -u", df)
        self.assertTrue(
            any(l.startswith("USER ") for l in df.splitlines()),
            "Dockerfile must drop privileges via a USER directive",
        )

    def test_runtime_tools_present(self):
        df = read("Dockerfile")
        # git, ripgrep and curl must be installed in the runtime stage.
        for tool in ("git", "ripgrep", "curl"):
            self.assertIn(tool, df, f"{tool} missing from Dockerfile")

    def test_entrypoint_wired_into_image(self):
        df = read("Dockerfile")
        self.assertIn("entrypoint.sh", df)
        self.assertIn("ENTRYPOINT", df)

    def test_zero_secret_contract_documented(self):
        # Spec 02 §2: the image must never carry API keys / bearer tokens.
        for secret in ("OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN"):
            self.assertNotIn(secret, read("Dockerfile"))


class EntrypointTestCase(unittest.TestCase):
    """docker/hermes-ax/entrypoint.sh — oneshot & long-lived actor dispatch."""

    def test_script_exists_and_executable(self):
        path = os.path.join(DOCKER_DIR, "entrypoint.sh")
        self.assertTrue(os.path.isfile(path), "entrypoint.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "entrypoint.sh not executable")

    def _run(self, *args, env=None):
        return run_script(
            os.path.join(DOCKER_DIR, "entrypoint.sh"), *args, env=(env or {})
        )

    def test_oneshot_invokes_hermes_z_with_task_goal(self):
        rc, out, _ = self._run(
            "--dry-run", env={"HERMES_TASK_GOAL": "Implement the counter smoke test."}
        )
        self.assertEqual(rc, 0)
        self.assertIn("hermes -z Implement the counter smoke test.", out)

    def test_oneshot_falls_back_to_agents_md(self):
        ws = os.path.join(REPO, ".test-workspace")
        os.makedirs(ws, exist_ok=True)
        try:
            with open(os.path.join(ws, "AGENTS.md"), "w") as fh:
                fh.write("# Task\nImplement the counter smoke test.\n")
            rc, out, _ = self._run(
                "--dry-run", env={"HERMES_AX_WORKSPACE": ws}
            )
            self.assertEqual(rc, 0)
            self.assertIn("hermes -z", out)
        finally:
            for name in ("AGENTS.md",):
                p = os.path.join(ws, name)
                if os.path.exists(p):
                    os.remove(p)
            os.rmdir(ws)

    def test_oneshot_without_goal_fails(self):
        rc, _, err = self._run("oneshot", "--dry-run")
        self.assertNotEqual(rc, 0)
        self.assertIn("no task goal provided", err)

    def test_serve_mode_is_long_lived(self):
        rc, out, _ = self._run("serve", "--dry-run")
        self.assertEqual(rc, 0)
        # Long-lived actor mode must start an interactive hermes session (stdio/REPL)
        # that stays resident for ax suspend / ax resume hibernation.
        self.assertIn("hermes chat", out)

    def test_unknown_argument_rejected(self):
        rc, _, err = self._run("--bogus")
        self.assertNotEqual(rc, 0)
        self.assertIn("unknown argument", err)


class BuildPushLocalTestCase(unittest.TestCase):
    """scripts/build_push_local.sh — build & push to the Spec 01 local registry."""

    def test_script_exists_and_executable(self):
        path = os.path.join(SCRIPTS, "build_push_local.sh")
        self.assertTrue(os.path.isfile(path), "build_push_local.sh missing")
        self.assertTrue(os.access(path, os.X_OK), "build_push_local.sh not executable")

    def _run(self, *args):
        return run_script(os.path.join(SCRIPTS, "build_push_local.sh"), *args)

    def test_default_registry_is_spec01_localhost_5000(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        # Spec 01 wires the local OCI registry at localhost:5000.
        self.assertIn("localhost:5000/hermes-ax:latest", out)

    def test_custom_tag_and_registry(self):
        rc, out, _ = self._run(
            "--dry-run", "--tag", "v1.2.3", "--registry", "hermes-ax-dev-registry.localhost:5000"
        )
        self.assertEqual(rc, 0)
        self.assertIn("hermes-ax-dev-registry.localhost:5000/hermes-ax:v1.2.3", out)

    def test_build_and_push_commands_present(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("docker build", out)
        self.assertIn("docker push", out)


if __name__ == "__main__":
    unittest.main()
