from __future__ import annotations

import http.cookiejar
import json
import os
import secrets
import shutil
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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(errors="backslashreplace")


@unittest.skipUnless(os.environ.get("HERMES_UI_SMOKE") == "1", "set HERMES_UI_SMOKE=1 to run the configured Webapp integration test")
class HermesWebappSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.run_id = uuid.uuid4().hex[:12]
        self.task_id = f"ui-smoke-{self.run_id}"
        self.source_name = f"source-{self.run_id}.md"
        self.source_path = ADAPTER / "inbox" / self.source_name
        self.task_path = ROOT / "tasks" / self.task_id
        self.session_id = f"ui-{self.run_id}"
        self.env = os.environ.copy()
        self.env.update(
            {
                "COMPOSE_PROJECT_NAME": os.environ.get("COMPOSE_PROJECT_NAME", "hermes-docs-harness"),
                "HERMES_IMAGE": os.environ.get("HERMES_IMAGE", "nousresearch/hermes-agent:v1.0.7"),
                "HERMES_DOCS_IMAGE": os.environ.get("HERMES_DOCS_IMAGE", "hermes-docs-harness:local"),
                "HERMES_CONTAINER_NAME": os.environ.get("HERMES_CONTAINER_NAME", "hermes-docs-harness"),
                "HERMES_DATA_VOLUME": os.environ.get("HERMES_DATA_VOLUME", "hermes-docs-harness-data"),
                "HERMES_LEARNED_VOLUME": os.environ.get("HERMES_LEARNED_VOLUME", "hermes-docs-harness-learned"),
                "HERMES_NETWORK_NAME": os.environ.get("HERMES_NETWORK_NAME", "hermes-docs-harness-net"),
                "HERMES_WEBAPP_PORT": os.environ.get("HERMES_WEBAPP_PORT", "9120"),
                "MSYS_NO_PATHCONV": "1",
                "MSYS2_ARG_CONV_EXCL": "*",
            }
        )
        self.base_url = f"http://127.0.0.1:{self.env['HERMES_WEBAPP_PORT']}"
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.authenticated = False
        self.session_created = False

    def tearDown(self) -> None:
        if self.authenticated and self.session_created:
            try:
                self._request(f"/api/sessions/{self.session_id}", method="DELETE")
            except urllib.error.HTTPError as exc:
                exc.close()
            except (OSError, urllib.error.URLError):
                pass
        self._compose("up", "-d", check=False)
        self.source_path.unlink(missing_ok=True)
        if self.task_path.exists():
            shutil.rmtree(self.task_path)

    def _run(self, args: list[str], *, check: bool = True, cwd: Path = ADAPTER, input_text: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(args, cwd=cwd, env=self.env, input=input_text, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        if check and result.returncode:
            self.fail(f"command failed ({' '.join(args)}):\n{result.stdout}\n{result.stderr}")
        return result

    def _compose(self, *args: str, check: bool = True, input_text: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess[str]:
        return self._run(["docker", "compose", *args], check=check, input_text=input_text, timeout=timeout)

    def _request(self, path: str, payload: dict | None = None, *, method: str | None = None, timeout: int = 30, opener=None):
        opener = opener or self.opener
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers={"Content-Type": "application/json"} if payload is not None else {},
            method=method,
        )
        with opener.open(request, timeout=timeout) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None

    def _wait_webapp(self) -> dict:
        deadline = time.monotonic() + 180
        last_error = None
        while time.monotonic() < deadline:
            try:
                _, status = self._request("/api/status", timeout=2, opener=urllib.request.build_opener())
                return status
            except urllib.error.HTTPError as exc:
                last_error = exc
                exc.close()
                time.sleep(2)
            except (OSError, ValueError, urllib.error.URLError) as exc:
                last_error = exc
                time.sleep(2)
        logs = self._compose("logs", "--no-color", "--tail", "120", "hermes", check=False)
        self.fail(f"Webapp did not become available: {last_error}\n{logs.stdout}\n{logs.stderr}")

    def _check_task(self) -> subprocess.CompletedProcess[str]:
        return self._run([sys.executable, "-m", "doc_harness", "check", f"tasks/{self.task_id}"], check=False, cwd=ROOT)

    def _agent_cycle(self, password: str, prompt: str) -> dict:
        script = r'''
import http.cookiejar
import json
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from websockets.sync.client import connect

base = options["base_url"]
task_id = options["task_id"]
stored_session_id = None
cookies = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))


def http_json(path, payload=None, method=None):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else (b"" if method == "POST" else None),
        headers={"Content-Type": "application/json"} if payload is not None else {},
        method=method,
    )
    with opener.open(request, timeout=30) as response:
        body = response.read()
        return json.loads(body) if body else None


try:
    http_json("/auth/password-login", {
        "provider": "basic", "username": "docs-admin", "password": options["password"], "next": "",
    })
    identity = http_json("/api/auth/me")
    assert identity["provider"] == "basic", identity
    print("ui: authenticated", file=sys.stderr, flush=True)
    ticket = http_json("/api/auth/ws-ticket", method="POST")["ticket"]
    uri = base.replace("http://", "ws://", 1) + "/api/ws?" + urllib.parse.urlencode({"ticket": ticket})
    with connect(uri, origin=base, proxy=None, open_timeout=30, close_timeout=5, max_size=16 * 1024 * 1024) as ws:
        ready = json.loads(ws.recv(timeout=30))
        assert ready["params"]["type"] == "gateway.ready", ready
        print("ui: websocket ready", file=sys.stderr, flush=True)
        request_number = 0
        completed = []

        def rpc(method, params):
            global request_number
            request_number += 1
            request_id = f"ui-{request_number}"
            ws.send(json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}, ensure_ascii=False))
            while True:
                frame = json.loads(ws.recv(timeout=1200))
                if frame.get("id") == request_id:
                    assert "error" not in frame, frame
                    return frame["result"]
                if frame.get("method") == "event" and frame.get("params", {}).get("type") == "message.complete":
                    completed.append(frame["params"])

        created = rpc("session.create", {
            "title": "Synthetic docs smoke",
            "cwd": "/opt/docs-harness",
        })
        session_id = created["session_id"]
        stored_session_id = created["stored_session_id"]
        session_ids = {session_id, stored_session_id}
        print(f"ui: session created runtime={session_id} stored={stored_session_id}", file=sys.stderr, flush=True)
        responses = []

        def turn(text):
            rpc("prompt.submit", {
                "session_id": stored_session_id, "text": text, "submission_id": f"ui-submit-{uuid.uuid4().hex}",
            })
            while True:
                if completed:
                    event = completed.pop(0)
                else:
                    while True:
                        frame = json.loads(ws.recv(timeout=1200))
                        if frame.get("method") == "event" and frame.get("params", {}).get("type") == "message.complete":
                            event = frame["params"]
                            break
                if event.get("session_id") in session_ids:
                    return event["payload"]

        checked = None
        skill_invoked = False
        for attempt in range(1, 4):
            if attempt == 1:
                text = options["prompt"]
                command, arg = text.split(maxsplit=1)
                assert command == "/docs-harness", command
                dispatched = rpc("command.dispatch", {
                    "session_id": stored_session_id, "name": "docs-harness", "arg": arg,
                })
                assert dispatched.get("type") == "skill" and dispatched.get("message"), dispatched
                text = dispatched["message"]
                skill_invoked = True
                print("ui: docs-harness skill dispatched", file=sys.stderr, flush=True)
            else:
                text = (
                    f"Продолжи задачу {task_id} с текущего состояния и заверши check, diff и finalize. "
                    f"Результат check: exit={checked.returncode}; {checked.stdout}; {checked.stderr}"
                )
            response = turn(text)
            responses.append({"status": response.get("status"), "text": response.get("text", "")})
            print(f"ui: turn {attempt} completed with {response.get('status')}", file=sys.stderr, flush=True)
            checked = subprocess.run(
                ["/opt/docs-harness-venv/bin/python", "-m", "doc_harness", "check", f"tasks/{task_id}"],
                cwd="/opt/docs-harness", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
            )
            if checked.returncode == 0 and Path(f"/opt/docs-harness/tasks/{task_id}/output/document.md").is_file():
                break
        else:
            raise AssertionError(f"agent did not finalize: {responses}; check={checked.stdout}; {checked.stderr}")
        print(json.dumps({
            "session_id": session_id,
            "stored_session_id": stored_session_id,
            "skill_invoked": skill_invoked,
            "responses": responses,
        }, ensure_ascii=False), flush=True)
except BaseException as exc:
    print(f"ui: client failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    if stored_session_id:
        try:
            http_json(f"/api/sessions/{urllib.parse.quote(stored_session_id, safe='')}", method="DELETE")
        except Exception:
            pass
    if isinstance(exc, SystemExit) and not exc.code:
        raise RuntimeError("container UI client exited without a report")
    raise
'''
        options = {
            "base_url": self.base_url,
            "password": password,
            "task_id": self.task_id,
            "prompt": prompt,
        }
        result = self._compose(
            "exec", "-T", "hermes", "/opt/hermes/.venv/bin/python", "-",
            input_text="options = " + repr(options) + "\n" + script,
            timeout=3700,
        )
        try:
            return json.loads(result.stdout.splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            self.fail(f"container UI client returned no JSON report: {exc}\nstdout={result.stdout!r}\nstderr={result.stderr!r}")

    def test_docs_harness_full_cycle_through_authenticated_webapp(self) -> None:
        expected = (
            "# Monthly export\n\n"
            "The monthly export contains 12 rows and uses UTF-8 encoding.\n"
            "The operator selects **Export** to create the file.\n"
        )
        original = expected.encode("utf-8")
        self.source_path.write_bytes(original)

        container = json.loads(self._run(["docker", "container", "inspect", self.env["HERMES_CONTAINER_NAME"]]).stdout)[0]
        labels = container["Config"]["Labels"]
        self.assertEqual(self.env["COMPOSE_PROJECT_NAME"], labels.get("com.docker.compose.project"))
        self.assertEqual("hermes", labels.get("com.docker.compose.service"))

        self._compose("stop")
        password = secrets.token_urlsafe(32)
        self._compose(
            "run", "--rm", "--no-deps", "-T", "--entrypoint", "/opt/hermes/.venv/bin/hermes", "hermes", "webapp", "password",
            "--username", "docs-admin", "--password-stdin", input_text=password + "\n",
        )
        self._compose("up", "-d")
        status = self._wait_webapp()
        self.assertTrue(status["auth_required"])
        self.assertIn("basic", status["auth_providers"])

        with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
            self._request("/api/auth/me", opener=urllib.request.build_opener())
        self.assertEqual(401, unauthenticated.exception.code)
        unauthenticated.exception.close()

        login_status, _ = self._request(
            "/auth/password-login",
            {"provider": "basic", "username": "docs-admin", "password": password, "next": ""},
            timeout=5,
        )
        self.assertEqual(200, login_status)
        self.authenticated = True
        _, identity = self._request("/api/auth/me")
        self.assertEqual("basic", identity["provider"])

        prompt = f"""/docs-harness
Выполни синтетическую задачу полностью и автономно, без вопросов: все входные данные заданы.
Рабочий каталог: /opt/docs-harness.
ID задачи: {self.task_id}
Тип: edit; язык: en; источник: /workspace/inbox/{self.source_name}; deliverable: document.md.
1. Создай задачу через /opt/docs-harness-venv/bin/python -m doc_harness new.
2. Запиши в work/document.md ровно следующий текст, сохранив пустые строки:
{expected}
3. В traceability.tsv оставь заголовок и одну строку REQ-001: output_location=document.md, source_ids=SRC-001, status=done, пустой comment, change_type=changed.
4. Последовательно выполни штатные check, diff и finalize. Исправляй только work/ и traceability.tsv, если check сообщает ошибку.
Не изменяй source/, inbox/, ядро, правила и skills. Не создавай learned skill.
Заверши только после finalize с нулевым кодом и верни фактический статус проверок.
"""
        result = self._agent_cycle(password, prompt)
        self.session_id = result["stored_session_id"]
        self.session_created = True
        self.assertTrue(result["skill_invoked"])
        for attempt, response in enumerate(result["responses"], 1):
            print(f"Webapp turn {attempt}: status={response['status']}; response={response['text'][:2000]}")
        checked = self._check_task()
        self.assertEqual(0, checked.returncode, f"{checked.stdout}\n{checked.stderr}")

        self.assertEqual(original, self.source_path.read_bytes())
        self.assertEqual(expected, (self.task_path / "output/document.md").read_text(encoding="utf-8"))
        self.assertIn("document.md", (self.task_path / "changes.patch").read_text(encoding="utf-8"))
        self.assertTrue((self.task_path / "validation.tsv").is_file())
        messages_status, messages = self._request(f"/api/sessions/{self.session_id}/messages")
        self.assertEqual(200, messages_status)
        self.assertTrue(messages)


if __name__ == "__main__":
    unittest.main()
