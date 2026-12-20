from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import unittest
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

    def _run(self, args: list[str], *, check: bool = True, cwd: Path = ADAPTER) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(args, cwd=cwd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=300, check=False)
        if check and result.returncode:
            self.fail(f"command failed ({' '.join(args)}):\n{result.stdout}\n{result.stderr}")
        return result

    def _compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self._run(["docker", "compose", *args], check=check)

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

    def test_isolated_build_full_cycle_and_read_only_mounts(self) -> None:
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
        sentinel_before = self._sentinel_snapshot()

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


if __name__ == "__main__":
    unittest.main()
