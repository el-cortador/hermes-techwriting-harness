from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

COMPOSE_LABEL = "com.docker.compose.project"
DEFAULTS = {
    "COMPOSE_PROJECT_NAME": "hermes-docs-harness",
    "HERMES_DOCS_IMAGE": "hermes-docs-harness:local",
    "HERMES_CONTAINER_NAME": "hermes-docs-harness",
    "HERMES_DATA_VOLUME": "hermes-docs-harness-data",
    "HERMES_LEARNED_VOLUME": "hermes-docs-harness-learned",
    "HERMES_NETWORK_NAME": "hermes-docs-harness-net",
    "HERMES_WEBAPP_PORT": "9120",
}


class PreflightError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    project: str
    image: str
    docs_image: str
    container: str
    data_volume: str
    learned_volume: str
    network: str
    port: int


def _read_env_file(path: Path) -> dict[str, str]:
    values = {}
    if not path.exists():
        return values
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        if "=" not in line:
            raise PreflightError(f"invalid .env entry at line {number}")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            raise PreflightError(f"empty .env key at line {number}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key] = value
    return values


def load_settings(directory: Path, environ: dict[str, str] | None = None) -> Settings:
    values = {**DEFAULTS, **_read_env_file(directory / ".env"), **(environ or {})}
    image = values.get("HERMES_IMAGE", "")
    if not image:
        raise PreflightError("set a version-pinned HERMES_IMAGE in .env")
    lowered = image.lower()
    if lowered.endswith((":latest", ":main", ":stable")) or ("@" not in image and ":" not in image.rsplit("/", 1)[-1]):
        raise PreflightError("HERMES_IMAGE must use a stable version tag or digest, not a moving/default tag")
    for key in ("COMPOSE_PROJECT_NAME", "HERMES_CONTAINER_NAME", "HERMES_DATA_VOLUME", "HERMES_LEARNED_VOLUME", "HERMES_NETWORK_NAME"):
        value = values[key]
        if value == "hermes" or value.startswith(("~", "/", "\\")) or ".hermes" in value:
            raise PreflightError(f"{key} must be a dedicated resource name, not generic Hermes state: {value!r}")
    if values["HERMES_NETWORK_NAME"] in {"host", "none", "bridge"}:
        raise PreflightError("HERMES_NETWORK_NAME must be a dedicated bridge network")
    try:
        port = int(values["HERMES_WEBAPP_PORT"])
    except ValueError as exc:
        raise PreflightError("HERMES_WEBAPP_PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise PreflightError("HERMES_WEBAPP_PORT must be between 1 and 65535")
    return Settings(
        values["COMPOSE_PROJECT_NAME"],
        image,
        values["HERMES_DOCS_IMAGE"],
        values["HERMES_CONTAINER_NAME"],
        values["HERMES_DATA_VOLUME"],
        values["HERMES_LEARNED_VOLUME"],
        values["HERMES_NETWORK_NAME"],
        port,
    )


def _run_command(runner: Callable, args: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        result = runner(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PreflightError(f"Docker command could not be executed: {args[0]}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "unknown error").strip()
        raise PreflightError(f"read-only Docker inspection failed ({' '.join(args)}): {detail}")
    return result


def _resource_names(runner: Callable, kind: str) -> set[str]:
    args = {
        "container": ["docker", "container", "ls", "-a", "--format", "{{.Names}}"],
        "volume": ["docker", "volume", "ls", "--format", "{{.Name}}"],
        "network": ["docker", "network", "ls", "--format", "{{.Name}}"],
    }[kind]
    return {line.strip() for line in _run_command(runner, args).stdout.splitlines() if line.strip()}


def _inspect_resource(runner: Callable, kind: str, name: str, project: str) -> dict | None:
    if name not in _resource_names(runner, kind):
        return None
    result = _run_command(runner, ["docker", kind, "inspect", name])
    try:
        document = json.loads(result.stdout)
        resource = document[0]
        labels = resource.get("Config", {}).get("Labels", {}) if kind == "container" else resource.get("Labels", {})
    except (json.JSONDecodeError, IndexError, TypeError, AttributeError) as exc:
        raise PreflightError(f"cannot establish ownership of {kind} {name}") from exc
    if not isinstance(labels, dict) or labels.get(COMPOSE_LABEL) != project:
        raise PreflightError(f"{kind} {name} exists but does not belong to Compose project {project}")
    return resource


def check_port_available(port: int, socket_factory: Callable = socket.socket) -> None:
    probe = socket_factory(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError as exc:
        raise PreflightError(f"host port {port} is not available on 127.0.0.1: {exc}") from exc
    finally:
        probe.close()


def check_docker_resources(settings: Settings, runner: Callable = subprocess.run) -> None:
    _run_command(runner, ["docker", "version", "--format", "{{.Server.Version}}"])
    resources = (
        ("container", settings.container),
        ("volume", settings.data_volume),
        ("volume", settings.learned_volume),
        ("network", settings.network),
    )
    for kind, name in resources:
        _inspect_resource(runner, kind, name, settings.project)
    for volume in (settings.data_volume, settings.learned_volume):
        result = _run_command(runner, ["docker", "container", "ls", "-a", "--filter", f"volume={volume}", "--format", "{{.Names}}"])
        users = {line.strip() for line in result.stdout.splitlines() if line.strip()}
        unexpected = users - {settings.container}
        if unexpected:
            raise PreflightError(f"volume {volume} is used by another container: {', '.join(sorted(unexpected))}")


def run_preflight(settings: Settings, runner: Callable = subprocess.run, socket_factory: Callable = socket.socket) -> None:
    check_port_available(settings.port, socket_factory)
    check_docker_resources(settings, runner)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only fail-closed preflight for the docs-harness Hermes adapter")
    parser.parse_args(argv)
    directory = Path(__file__).resolve().parent
    try:
        settings = load_settings(directory, os.environ.copy())
        run_preflight(settings)
    except PreflightError as exc:
        print(f"PREFLIGHT FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"PREFLIGHT OK: project={settings.project} container={settings.container} port={settings.port}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
