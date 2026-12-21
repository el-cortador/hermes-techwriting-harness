from __future__ import annotations

import http.cookiejar
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).parents[1]
ADAPTER = ROOT / "adapters/hermes"


@unittest.skipUnless(os.environ.get("HERMES_DOCKER_SMOKE") == "1", "set HERMES_DOCKER_SMOKE=1 to run Docker integration tests")
class HermesDockerSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:12]
        self.project = f"hermes-docs-test-{self.run_id}"
        self.sentinel = f"hermes-sentinel-test-{self.run_id}"
        self.sentinel_volume = f"{self.sentinel}-data"
        self.sentinel_network = f"{self.sentinel}-net"
        self.task_id = f"docker-smoke-{self.run_id}"
        self.source_name = f"source-{self.run_id}.md"
        self.source_path = ADAPTER / "inbox" / self.source_name
        self.task_path = ROOT / "tasks" / self.task_id
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.env = os.environ.copy()
        self.env.update(
            {
                "COMPOSE_PROJECT_NAME": self.project,
                "HERMES_IMAGE": os.environ.get("HERMES_IMAGE", "nousresearch/hermes-agent:v1.0.7"),
                "HERMES_DOCS_IMAGE": f"{self.project}:local",
                "HERMES_CONTAINER_NAME": self.project,
                "HERMES_DATA_VOLUME": f"{self.project}-data",
                "HERMES_LEARNED_VOLUME": f"{self.project}-learned",
                "HERMES_NETWORK_NAME": f"{self.project}-net",
                "HERMES_WEBAPP_PORT": str(port),
                "MSYS_NO_PATHCONV": "1",
                "MSYS2_ARG_CONV_EXCL": "*",
            }
        )

    def tearDown(self) -> None:
        self._compose("down", check=False)
        for volume in (f"{self.project}-data", f"{self.project}-learned"):
            self._run(["docker", "volume", "rm", volume], check=False)
        self._run(["docker", "image", "rm", self.env["HERMES_DOCS_IMAGE"]], check=False)
        self._run(["docker", "rm", "-f", self.sentinel], check=False)
        self._run(["docker", "volume", "rm", self.sentinel_volume], check=False)
        self._run(["docker", "network", "rm", self.sentinel_network], check=False)
        self.source_path.unlink(missing_ok=True)
        if self.task_path.exists():
            shutil.rmtree(self.task_path)

    def _run(self, args: list[str], *, check: bool = True, cwd: Path = ADAPTER, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(args, cwd=cwd, env=self.env, input=input_text, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)
        if check and result.returncode:
            self.fail(f"command failed ({' '.join(args)}):\n{result.stdout}\n{result.stderr}")
        return result

    def _compose(self, *args: str, check: bool = True, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        return self._run(["docker", "compose", *args], check=check, input_text=input_text)

    def _python(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self._compose(
            "run", "--rm", "--no-deps", "--entrypoint", "/opt/docs-harness-venv/bin/python", "hermes", "-m", "doc_harness", *args, check=check
        )

    def _sentinel_snapshot(self) -> tuple[list, list, list, str]:
        container = json.loads(self._run(["docker", "container", "inspect", self.sentinel]).stdout)
        volume = json.loads(self._run(["docker", "volume", "inspect", self.sentinel_volume]).stdout)
        network = json.loads(self._run(["docker", "network", "inspect", self.sentinel_network]).stdout)
        marker = self._run(["docker", "exec", self.sentinel, "/bin/sh", "-c", "read value < /data/sentinel; printf '%s' \"$value\""]).stdout
        return container, volume, network, marker

    def _start_sentinel(self) -> tuple[list, list, list, str]:
        self._run(["docker", "network", "create", self.sentinel_network])
        self._run(["docker", "volume", "create", self.sentinel_volume])
        self._run(
            [
                "docker", "run", "-d", "--name", self.sentinel,
                "--network", self.sentinel_network,
                "--volume", f"{self.sentinel_volume}:/data",
                "--entrypoint", "/bin/sh", self.env["HERMES_IMAGE"],
                "-c", "while :; do sleep 3600; done",
            ]
        )
        self._run(["docker", "exec", self.sentinel, "/bin/sh", "-c", "printf unchanged > /data/sentinel"])
        return self._sentinel_snapshot()

    def _configure_hermes(self) -> None:
        script = (
            "set -eu; h=/opt/hermes/.venv/bin/hermes; "
            "$h config set webapp.enabled true; "
            "$h config set webapp.host 0.0.0.0; "
            "$h config set webapp.port 9120; "
            f"$h config set webapp.public_url http://localhost:{self.env['HERMES_WEBAPP_PORT']}; "
            "$h config set skills.write_approval true; "
            "$h config set skills.create_dir /opt/data/learned-skills; "
            "$h config set memory.write_approval true; "
            "$h config set curator.enabled true; "
            "$h config set curator.consolidate false; "
            "$h config set curator.prune_builtins false; "
            "$h config set curator.backup.enabled true; "
            "$h config set curator.backup.keep 5; "
            "$h config set security.allow_lazy_installs false"
        )
        self._compose("run", "--rm", "--no-deps", "--entrypoint", "/bin/sh", "hermes", "-c", script)

    def _webapp_json(self, path: str, opener=None):
        opener = opener or urllib.request.build_opener()
        with opener.open(f"http://127.0.0.1:{self.env['HERMES_WEBAPP_PORT']}{path}", timeout=2) as response:
            return json.load(response)

    def _wait_webapp(self) -> dict:
        deadline = time.monotonic() + 180
        last_error = None
        while time.monotonic() < deadline:
            try:
                return self._webapp_json("/api/status")
            except urllib.error.HTTPError as exc:
                last_error = exc
                exc.close()
                time.sleep(2)
            except (OSError, ValueError, urllib.error.URLError) as exc:
                last_error = exc
                time.sleep(2)
        logs = self._compose("logs", "--no-color", "--tail", "120", "hermes", check=False)
        self.fail(f"Webapp did not become available: {last_error}\n{logs.stdout}\n{logs.stderr}")

    def test_isolated_build_full_cycle_and_read_only_mounts(self) -> None:
        sentinel_before = self._start_sentinel()

        self._run([sys.executable, "preflight.py"])
        self._compose("build")
        entrypoint = json.loads(self._run(["docker", "image", "inspect", self.env["HERMES_DOCS_IMAGE"], "--format", "{{json .Config.Entrypoint}}"]).stdout)
        self.assertEqual(["/opt/hermes/docker/entrypoint-dispatch.sh"], entrypoint)
        self.assertIn("create an isolated documentation task", self._python("--help").stdout)

        original = b"# Generic source\n\nConfirmed example text.\n"
        self.source_path.write_bytes(original)
        self._python(
            "new", "--id", self.task_id, "--type", "edit", "--goal", "Update the generic example",
            "--language", "en", "--source", f"/workspace/inbox/{self.source_name}",
        )
        (self.task_path / "work/document.md").write_text("# Generic result\n\nConfirmed example text.\n", encoding="utf-8")
        (self.task_path / "traceability.tsv").write_text(
            "requirement_id\toutput_location\tsource_ids\tstatus\tcomment\tchange_type\n"
            "REQ-001\tdocument.md\tSRC-001\tdone\tGeneric smoke fixture\tchanged\n",
            encoding="utf-8",
        )
        self._python("check", f"tasks/{self.task_id}")
        self._python("diff", f"tasks/{self.task_id}")
        self.assertIn("document.md", (self.task_path / "changes.patch").read_text(encoding="utf-8"))
        self._python("finalize", f"tasks/{self.task_id}")
        self.assertEqual(original, self.source_path.read_bytes())
        output = self.task_path / "output/document.md"
        self.assertEqual("# Generic result\n\nConfirmed example text.\n", output.read_text(encoding="utf-8"))

        for target in (
            f"/opt/docs-harness/doc_harness/write-{self.run_id}",
            f"/opt/data/skills/docs-harness/write-{self.run_id}",
            f"/workspace/inbox/write-{self.run_id}",
        ):
            attempt = self._compose("run", "--rm", "--no-deps", "--entrypoint", "/bin/touch", "hermes", target, check=False)
            self.assertNotEqual(0, attempt.returncode, target)
        self._python("check", f"tasks/{self.task_id}")
        self.assertEqual(original, self.source_path.read_bytes())
        self.assertEqual(sentinel_before, self._sentinel_snapshot())

    def test_webapp_auth_lifecycle_and_persistent_state(self) -> None:
        sentinel_before = self._start_sentinel()
        self._run([sys.executable, "preflight.py"])
        self._compose("build")
        self._configure_hermes()

        original = b"# Generic source\n\nConfirmed example text.\n"
        self.source_path.write_bytes(original)
        self._python(
            "new", "--id", self.task_id, "--type", "edit", "--goal", "Preserve the generic task",
            "--language", "en", "--source", f"/workspace/inbox/{self.source_name}",
        )
        password = secrets.token_urlsafe(32)
        self._compose(
            "run", "--rm", "--no-deps", "-T", "--entrypoint", "/opt/hermes/.venv/bin/hermes", "hermes", "webapp", "password",
            "--username", "docs-admin", "--password-stdin", input_text=password + "\n",
        )
        self._compose("up", "-d")
        status = self._wait_webapp()
        self.assertTrue(status["auth_required"])
        self.assertIn("basic", status["auth_providers"])

        container = json.loads(self._run(["docker", "container", "inspect", self.project]).stdout)[0]
        bindings = container["HostConfig"]["PortBindings"]
        self.assertEqual({"9120/tcp": [{"HostIp": "127.0.0.1", "HostPort": self.env["HERMES_WEBAPP_PORT"]}]}, bindings)
        self.assertNotIn("8642/tcp", bindings)
        self.assertNotIn("9119/tcp", bindings)

        with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
            self._webapp_json("/api/auth/me")
        self.assertEqual(401, unauthenticated.exception.code)

        cookies = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
        login = urllib.request.Request(
            f"http://127.0.0.1:{self.env['HERMES_WEBAPP_PORT']}/auth/password-login",
            data=json.dumps({"provider": "basic", "username": "docs-admin", "password": password, "next": ""}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login, timeout=5) as response:
            self.assertEqual(200, response.status)
        identity = self._webapp_json("/api/auth/me", opener)
        self.assertEqual("basic", identity["provider"])

        rejected_skill = f"generic-rejected-{self.run_id}"
        approved_skill = f"generic-approved-{self.run_id}"
        baseline_before = (ADAPTER / "skills/docs-harness/SKILL.md").read_bytes()
        self._compose("stop")
        learning_script = f'''
import json
from pathlib import Path

from approval import write_approval as wa
from hermes_cli.write_approval_commands import handle_pending_subcommand as review
from tools.skill_manager_tool import skill_manage

learned = Path("/opt/data/learned-skills")
baseline = Path("/opt/data/skills/docs-harness/SKILL.md")
baseline_before = baseline.read_bytes()
report = {{}}

def stage(name):
    content = (
        "---\\nname: " + name + "\\n"
        "description: Use when validating documentation before completion.\\n---\\n\\n"
        "# Validation procedure\\n\\nRun the prescribed checks and inspect their exit codes.\\n"
    )
    result = json.loads(skill_manage("create", name, content=content))
    assert result.get("staged") is True, result
    pending_id = result["pending_id"]
    assert wa.get_pending(wa.SKILLS, pending_id)["payload"]["name"] == name
    assert not (learned / name).exists()
    diff = review(wa.SKILLS, ["diff", pending_id])
    assert name in diff and "Validation procedure" in diff, diff
    return pending_id

rejected_name = "{rejected_skill}"
rejected_id = stage(rejected_name)
message = review(wa.SKILLS, ["reject", rejected_id])
assert message.startswith("Rejected pending"), message
assert wa.get_pending(wa.SKILLS, rejected_id) is None
assert not (learned / rejected_name).exists()
report["rejected"] = rejected_id

approved_name = "{approved_skill}"
approved_id = stage(approved_name)
message = review(wa.SKILLS, ["approve", approved_id])
assert message.startswith("Approved 1"), message
assert wa.get_pending(wa.SKILLS, approved_id) is None
assert (learned / approved_name / "SKILL.md").is_file()
report["approved"] = approved_id

baseline_id = stage("docs-harness")
message = review(wa.SKILLS, ["approve", baseline_id])
assert message.startswith("Approved 0") and "Failed:" in message, message
assert wa.get_pending(wa.SKILLS, baseline_id) is not None
assert baseline.read_bytes() == baseline_before
assert review(wa.SKILLS, ["reject", baseline_id]).startswith("Rejected pending")
assert baseline.read_bytes() == baseline_before
report["baseline_rejected"] = baseline_id
print(json.dumps(report))
'''
        learning = self._compose(
            "run", "--rm", "--no-deps", "-T", "--entrypoint", "/opt/hermes/.venv/bin/python", "hermes", "-", input_text=learning_script,
        )
        learning_result = json.loads(learning.stdout)
        self.assertEqual({"rejected", "approved", "baseline_rejected"}, set(learning_result))
        self.assertEqual(baseline_before, (ADAPTER / "skills/docs-harness/SKILL.md").read_bytes())
        self._compose("up", "-d")
        self._wait_webapp()
        self.assertEqual("basic", self._webapp_json("/api/auth/me", opener)["provider"])
        self._compose("exec", "-T", "hermes", "/bin/test", "!", "-e", f"/opt/data/learned-skills/{rejected_skill}")

        self._compose("exec", "-T", "hermes", "hermes", "curator", "lock", "docs-harness")
        self._compose("exec", "-T", "hermes", "/bin/sh", "-c", f"printf generic > /opt/data/learned-skills/marker-{self.run_id}")
        attempt = self._compose("exec", "-T", "hermes", "/bin/touch", f"/opt/docs-harness/doc_harness/write-{self.run_id}", check=False)
        self.assertNotEqual(0, attempt.returncode)

        self._compose("stop")
        self.assertEqual(sentinel_before, self._sentinel_snapshot())
        self._compose("start")
        self._wait_webapp()
        self.assertEqual("basic", self._webapp_json("/api/auth/me", opener)["provider"])

        self._compose("down")
        self._run(["docker", "volume", "inspect", self.env["HERMES_DATA_VOLUME"]])
        self._run(["docker", "volume", "inspect", self.env["HERMES_LEARNED_VOLUME"]])
        self.assertEqual(sentinel_before, self._sentinel_snapshot())
        self._compose("up", "-d")
        self._wait_webapp()
        self.assertEqual("basic", self._webapp_json("/api/auth/me", opener)["provider"])
        self.assertEqual("true", self._compose("exec", "-T", "hermes", "hermes", "config", "get", "skills.write_approval").stdout.strip().lower())
        self._compose("exec", "-T", "hermes", "/bin/test", "-f", f"/opt/data/learned-skills/marker-{self.run_id}")
        self._compose("exec", "-T", "hermes", "/bin/test", "-f", f"/opt/data/learned-skills/{approved_skill}/SKILL.md")
        self._compose("exec", "-T", "hermes", "/bin/test", "!", "-e", f"/opt/data/learned-skills/{rejected_skill}")
        self.assertEqual(baseline_before, (ADAPTER / "skills/docs-harness/SKILL.md").read_bytes())
        self._compose("exec", "-T", "hermes", "/bin/test", "-f", f"/opt/docs-harness/tasks/{self.task_id}/task.toml")
        self.assertEqual(original, self.source_path.read_bytes())
        self.assertEqual(sentinel_before, self._sentinel_snapshot())


if __name__ == "__main__":
    unittest.main()
