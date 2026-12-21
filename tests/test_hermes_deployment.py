from __future__ import annotations

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

import yaml

ROOT = Path(__file__).parents[1]
ADAPTER = ROOT / "adapters/hermes"
SPEC = importlib.util.spec_from_file_location("hermes_preflight", ADAPTER / "preflight.py")
preflight = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = preflight
SPEC.loader.exec_module(preflight)


class HermesDeploymentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.compose = yaml.safe_load((ADAPTER / "docker-compose.yml").read_text(encoding="utf-8"))
        self.config = yaml.safe_load((ADAPTER / "config.yaml.example").read_text(encoding="utf-8"))

    def test_compose_and_config_parse_with_required_services(self) -> None:
        self.assertEqual("${COMPOSE_PROJECT_NAME:-hermes-docs-harness}", self.compose["name"])
        self.assertEqual(["hermes"], list(self.compose["services"]))
        service = self.compose["services"]["hermes"]
        self.assertEqual(["gateway", "run"], service["command"])
        self.assertEqual("false", service["environment"]["API_SERVER_ENABLED"])
        self.assertTrue(self.config["webapp"]["enabled"])
        self.assertEqual("0.0.0.0", self.config["webapp"]["host"])
        self.assertEqual(9120, self.config["webapp"]["port"])
        self.assertEqual("http://localhost:9120", self.config["webapp"]["public_url"])

    def test_dedicated_resources_and_no_shared_state(self) -> None:
        service = self.compose["services"]["hermes"]
        self.assertEqual("${HERMES_CONTAINER_NAME:-hermes-docs-harness}", service["container_name"])
        self.assertEqual("${HERMES_DATA_VOLUME:-hermes-docs-harness-data}", self.compose["volumes"]["hermes-data"]["name"])
        self.assertEqual("${HERMES_LEARNED_VOLUME:-hermes-docs-harness-learned}", self.compose["volumes"]["hermes-learned"]["name"])
        self.assertEqual("${HERMES_NETWORK_NAME:-hermes-docs-harness-net}", self.compose["networks"]["hermes-docs-net"]["name"])
        self.assertNotIn("network_mode", service)
        self.assertNotIn("privileged", service)
        self.assertNotIn("env_file", service)
        for volume in self.compose["volumes"].values():
            self.assertNotIn("external", volume)
        self.assertNotIn("external", self.compose["networks"]["hermes-docs-net"])
        mounts = service["volumes"]
        self.assertNotIn("~/.hermes:/opt/data", mounts)
        self.assertFalse(any("/var/run/docker.sock" in mount for mount in mounts))

    def test_loopback_webapp_and_no_api_dashboard_ports(self) -> None:
        ports = self.compose["services"]["hermes"]["ports"]
        self.assertEqual(["127.0.0.1:${HERMES_WEBAPP_PORT:-9120}:9120"], ports)
        self.assertFalse(any(port.startswith(("0.0.0.0", "8642", "9119")) or ":8642:" in port or ":9119:" in port for port in ports))

    def test_mount_permissions_and_learned_volume(self) -> None:
        mounts = self.compose["services"]["hermes"]["volumes"]
        for expected in (
            "hermes-data:/opt/data",
            "hermes-learned:/opt/data/learned-skills",
            "../../:/opt/docs-harness:ro",
            "../../tasks:/opt/docs-harness/tasks:rw",
            "./inbox:/workspace/inbox:ro",
            "./skills/docs-harness:/opt/data/skills/docs-harness:ro",
        ):
            self.assertIn(expected, mounts)
        self.assertEqual("/opt/data/learned-skills", self.config["skills"]["create_dir"])

    def test_self_learning_approval_and_consolidation_settings(self) -> None:
        self.assertTrue(self.config["skills"]["write_approval"])
        self.assertTrue(self.config["memory"]["write_approval"])
        self.assertFalse(self.config["curator"]["consolidate"])
        self.assertFalse(self.config["curator"]["prune_builtins"])
        self.assertTrue(self.config["curator"]["backup"]["enabled"])
        self.assertEqual(5, self.config["curator"]["backup"]["keep"])
        self.assertFalse(self.config["security"]["allow_lazy_installs"])

    def test_dockerfile_preserves_entrypoint_and_separate_venv(self) -> None:
        text = (ADAPTER / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ARG HERMES_IMAGE\nFROM ${HERMES_IMAGE}", text)
        self.assertNotIn("ENTRYPOINT", text)
        self.assertNotIn("USER root", text)
        self.assertIn("/opt/docs-harness-venv/bin/python", text)
        self.assertNotIn("pip install", text.split("/opt/hermes/.venv")[0] if "/opt/hermes/.venv" in text else "")
        self.assertNotIn("/opt/hermes/.venv/bin/pip", text)
        self.assertIn("PyYAML==6.0.3", text)
        self.assertIn("COPY --chmod=0755 adapters/hermes/cont-init.d/00-docs-harness-permissions", text)
        permissions = (ADAPTER / "cont-init.d/00-docs-harness-permissions").read_text(encoding="utf-8")
        self.assertIn("find /opt/data", permissions)
        self.assertIn("find /opt/data/learned-skills -exec chown hermes:hermes", permissions)
        self.assertIn("-path /opt/data/skills/docs-harness", permissions)
        self.assertNotIn("chown -R", permissions)
        env_example = (ADAPTER / ".env.example").read_text(encoding="utf-8")
        self.assertIn("HERMES_IMAGE=nousresearch/hermes-agent:v1.0.7", env_example)
        self.assertNotIn(":latest", env_example)
        self.assertNotIn(":main", env_example)

    def test_base_skill_and_self_learning_rules(self) -> None:
        skill = (ADAPTER / "skills/docs-harness/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\nname: docs-harness\ndescription: "))
        self.assertIn("/opt/docs-harness/AGENTS.md", skill)
        self.assertIn("references/self-learning.md", skill)
        self.assertTrue((ADAPTER / "skills/docs-harness/references/self-learning.md").is_file())
        learning = (ADAPTER / "skills/docs-harness/references/self-learning.md").read_text(encoding="utf-8")
        for command in ("/skills pending", "/skills diff <id>", "/skills approve <id>", "/skills reject <id>"):
            self.assertIn(command, learning)
        self.assertIn("hermes curator lock docs-harness", learning)
        self.assertIn("policy check, а не sandbox", learning)
        self.assertIn("а не к прямым записям", learning)

    def test_forbidden_docker_lifecycle_commands_are_absent(self) -> None:
        texts = [(ADAPTER / name).read_text(encoding="utf-8") for name in ("Dockerfile", "docker-compose.yml", "preflight.py")]
        combined = "\n".join(texts)
        for forbidden in ("system prune", "volume prune", "network prune", "down --volumes", "network_mode: host", "privileged: true"):
            self.assertNotIn(forbidden, combined)

    def test_readme_documents_scoped_lifecycle_review_and_backup(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for expected in (
            "python preflight.py",
            "docker compose run --rm --no-deps hermes setup",
            "hermes webapp password --username docs-admin",
            "docker compose exec hermes hermes curator lock docs-harness",
            "docker compose exec hermes hermes webapp --status",
            "/skills pending",
            "/skills diff <id>",
            "/skills approve <id>",
            "/skills reject <id>",
            "policy check, а не sandbox",
            "а не к прямым записям",
            "hermes-learned",
            "docker compose stop",
            "docker compose start",
            "docker compose down",
            "HERMES_DOCKER_SMOKE=1",
            "HERMES_UI_SMOKE=1",
        ):
            self.assertIn(expected, readme)
        for forbidden in ("docker system prune", "docker volume prune", "docker network prune", "down --volumes"):
            self.assertNotIn(forbidden, readme)

    def test_preflight_rejects_moving_image_and_generic_resources(self) -> None:
        with self.assertRaises(preflight.PreflightError):
            preflight.load_settings(ADAPTER, {})
        for image in ("nousresearch/hermes-agent:latest", "nousresearch/hermes-agent:main", "nousresearch/hermes-agent"):
            with self.subTest(image=image), self.assertRaises(preflight.PreflightError):
                preflight.load_settings(ADAPTER, {"HERMES_IMAGE": image})
        with self.assertRaises(preflight.PreflightError):
            preflight.load_settings(ADAPTER, {"HERMES_IMAGE": "nousresearch/hermes-agent:v1.0.7", "HERMES_CONTAINER_NAME": "hermes"})
        settings = preflight.load_settings(ADAPTER, {"HERMES_IMAGE": "nousresearch/hermes-agent:v1.0.7"})
        self.assertEqual("hermes-docs-harness", settings.project)

    def test_preflight_detects_resource_collision_without_mutations(self) -> None:
        calls = []

        def runner(args, **kwargs):
            calls.append(args)
            if args[:3] == ["docker", "container", "ls"]:
                return subprocess.CompletedProcess(args, 0, "docs-demo\n", "")
            if args[:3] == ["docker", "container", "inspect"]:
                return subprocess.CompletedProcess(args, 0, '[{"Config":{"Labels":{"com.docker.compose.project":"other"}}}]', "")
            raise AssertionError(args)

        with self.assertRaises(preflight.PreflightError):
            preflight._inspect_resource(runner, "container", "docs-demo", "expected")
        self.assertEqual([
            ["docker", "container", "ls", "-a", "--format", "{{.Names}}"],
            ["docker", "container", "inspect", "docs-demo"],
        ], calls)

    def test_preflight_detects_volume_used_by_other_container(self) -> None:
        settings = preflight.Settings("project", "image:v1", "docs:local", "docs-container", "docs-data", "docs-learned", "docs-net", 9120)
        calls = []

        def runner(args, **kwargs):
            calls.append(args)
            if "volume=docs-data" in args:
                return subprocess.CompletedProcess(args, 0, "other-container\n", "")
            if "--format" in args and args[-1] in {"{{.Names}}", "{{.Name}}"}:
                return subprocess.CompletedProcess(args, 0, "", "")
            return subprocess.CompletedProcess(args, 0, "29.0.0\n", "")

        with self.assertRaises(preflight.PreflightError) as raised:
            preflight.check_docker_resources(settings, runner)
        self.assertIn("other-container", str(raised.exception))
        self.assertTrue(all(args[1] in {"version", "container", "volume", "network"} for args in calls))
        self.assertFalse(any(action in args for args in calls for action in ("create", "rm", "stop", "restart", "prune")))

    def test_preflight_fails_on_occupied_port_before_docker_changes(self) -> None:
        settings = preflight.Settings("project", "image:v1", "docs:local", "docs-container", "docs-data", "docs-learned", "docs-net", 9120)
        probe = Mock()
        probe.bind.side_effect = OSError("address already in use")
        runner = Mock(side_effect=AssertionError("Docker must not be called after port failure"))
        with self.assertRaises(preflight.PreflightError):
            preflight.run_preflight(settings, runner, lambda *args, **kwargs: probe)
        probe.close.assert_called_once()
        runner.assert_not_called()

    def test_preflight_fails_closed_when_docker_is_unavailable(self) -> None:
        settings = preflight.Settings("project", "image:v1", "docs:local", "docs-container", "docs-data", "docs-learned", "docs-net", 9120)

        def runner(args, **kwargs):
            return subprocess.CompletedProcess(args, 1, "", "daemon unavailable")

        with self.assertRaises(preflight.PreflightError) as raised:
            preflight.check_docker_resources(settings, runner)
        self.assertIn("daemon unavailable", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
