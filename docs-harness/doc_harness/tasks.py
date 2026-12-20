from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import tomllib
from pathlib import Path

from .files import (
    HarnessError,
    default_harness_root,
    iter_files,
    safe_relative_path,
    sha256_file,
    write_tsv,
)

SUPPORTED_TYPES = {
    "create",
    "edit",
    "review",
    "localize",
    "specification",
    "spec2doc",
    "api-docs",
    "ui-guide",
    "release-notes",
    "formal-docs",
}

TYPE_DEFAULTS = {
    "api-docs": ("openapi_pair", "document", "api.md"),
    "ui-guide": ("screenshot", "document", "ui-guide.md"),
    "release-notes": ("jira_export", "release_notes", "release-notes.md"),
    "formal-docs": ("formal_documents", "document", "formal/specification.md"),
    "review": ("file", "document", "review.md"),
}

REGISTER_FIELDS = ["source_id", "original_path", "source_path", "sha256", "kind", "locator"]
TRACE_FIELDS = ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"]
PAIR_FIELDS = ["source_file", "target_file", "source_language", "target_language"]


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _source_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        return "markdown"
    if suffix in {".txt", ".text"}:
        return "text"
    if suffix == ".docx":
        return "docx"
    if suffix == ".pdf":
        return "pdf"
    if suffix in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp"}:
        return "image"
    if suffix in {".fig", ".figma"}:
        return "figma"
    if suffix in {".yaml", ".yml"}:
        return "api"
    if suffix == ".json":
        return "task"
    return "other"


def _validate_task_id(task_id: str) -> None:
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", task_id):
        raise HarnessError("task id must contain only ASCII letters, digits, '-' and '_' and cannot be '.' or '..'")
    if task_id.upper() in reserved or task_id.endswith((".", " ")):
        raise HarnessError(f"task id is not a portable directory name: {task_id!r}")


def _load_harness_config(harness_root: Path) -> dict:
    with (harness_root / "harness.toml").open("rb") as stream:
        return tomllib.load(stream)


def _copy_entry(source: Path, target: Path, excludes: set[str], original_root: Path) -> list[tuple[str, Path, Path, str, str]]:
    if source.is_symlink():
        raise HarnessError(f"symbolic links are not allowed in sources: {source}")
    target.mkdir(parents=True, exist_ok=True)
    copied: list[tuple[str, Path, Path, str, str]] = []
    if source.is_file():
        destination = target / source.name
        shutil.copy2(source, destination)
        copied.append((str(source), destination, destination, sha256_file(destination), _source_kind(source)))
        return copied
    if not source.is_dir():
        raise HarnessError(f"source is neither a regular file nor a directory: {source}")

    def copy_directory(current: Path, destination: Path) -> None:
        destination.mkdir(parents=True, exist_ok=True)
        for child in sorted(current.iterdir(), key=lambda item: item.name):
            if child.name in excludes:
                continue
            if child.is_symlink():
                raise HarnessError(f"symbolic links are not allowed in sources: {child}")
            child_target = destination / child.name
            if child.is_dir():
                copy_directory(child, child_target)
            elif child.is_file():
                shutil.copy2(child, child_target)
                copied.append((str(child), child_target, child_target, sha256_file(child_target), _source_kind(child)))
            else:
                raise HarnessError(f"unsupported source entry: {child}")

    copy_directory(source, target / source.name)
    return copied


def _write_task_toml(
    path: Path,
    task_id: str,
    task_type: str,
    goal: str,
    language: str,
    document_type: str,
    input_mode: str,
    output_type: str,
    deliverables: list[str],
    requirements: list[str],
) -> None:
    lines = [
        f"id = {_toml_string(task_id)}",
        f"type = {_toml_string(task_type)}",
        f"language = {_toml_string(language)}",
        'output_format = "markdown"',
        f"goal = {_toml_string(goal)}",
        f"document_type = {_toml_string(document_type)}",
        f"input_mode = {_toml_string(input_mode)}",
        f"output_type = {_toml_string(output_type)}",
        'audience = "unspecified"',
        'detail_level = "standard"',
        "allow_network = false",
        "allow_original_writes = false",
        "",
        "deliverables = [",
        *(f"  {_toml_string(item)}," for item in deliverables),
        "]",
        "",
    ]
    for index, requirement in enumerate(requirements, 1):
        lines.extend(
            [
                "[[requirements]]",
                f'id = "REQ-{index:03d}"',
                f"text = {_toml_string(requirement)}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def new_task(
    task_id: str,
    task_type: str,
    goal: str,
    language: str,
    sources: list[str | os.PathLike[str]],
    *,
    harness_root: str | os.PathLike[str] | None = None,
    document_type: str = "generic",
    input_mode: str | None = None,
    output_type: str | None = None,
    deliverables: list[str] | None = None,
    requirements: list[str] | None = None,
) -> Path:
    _validate_task_id(task_id)
    if task_type not in SUPPORTED_TYPES:
        raise HarnessError(f"unsupported task type: {task_type}")
    if not goal.strip():
        raise HarnessError("goal must not be empty")
    if language not in {"ru", "en"}:
        raise HarnessError("language must be 'ru' or 'en'")
    if not sources:
        raise HarnessError("at least one --source is required")
    for deliverable in deliverables or []:
        safe_relative_path(deliverable)

    harness_root = Path(harness_root) if harness_root else default_harness_root()
    harness_root = harness_root.resolve()
    harness_config = _load_harness_config(harness_root)
    tasks_root_value = harness_config.get("tasks_root", "tasks")
    tasks_root = Path(tasks_root_value)
    if not tasks_root.is_absolute():
        tasks_root = harness_root / tasks_root
    tasks_root.mkdir(parents=True, exist_ok=True)
    target = tasks_root / task_id
    if target.is_symlink():
        raise HarnessError(f"task directory cannot be a symbolic link: {target}")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise HarnessError(f"task directory already exists and is not empty: {target}")

    source_paths = [Path(source).expanduser().resolve() for source in sources]
    for source in source_paths:
        if not source.exists():
            raise HarnessError(f"source does not exist: {source}")
        if source == tasks_root or tasks_root in source.parents:
            raise HarnessError("a task directory cannot be used as a new task source")
    names = [source.name for source in source_paths]
    if len(set(names)) != len(names):
        raise HarnessError(f"source name collision: {', '.join(names)}")

    default_input, default_output, default_deliverable = TYPE_DEFAULTS.get(task_type, ("file", "document", "document.md"))
    input_mode = input_mode or default_input
    output_type = output_type or default_output
    deliverables = deliverables or [default_deliverable]
    requirements = requirements or [goal]
    excludes = set(harness_config.get("source_excludes", [".git", "output"]))
    staging = Path(tempfile.mkdtemp(prefix=f".{task_id}-", dir=tasks_root))
    try:
        for directory in ("source", "work", "output"):
            (staging / directory).mkdir()
        copied = []
        for source in source_paths:
            copied.extend(_copy_entry(source, staging / "source", excludes, source))
        copied.sort(key=lambda row: row[1].relative_to(staging / "source").as_posix())
        shutil.copytree(staging / "source", staging / "work", dirs_exist_ok=True)

        rows = []
        hashes = []
        for index, (original, copied_path, _, digest, kind) in enumerate(copied, 1):
            relative = copied_path.relative_to(staging).as_posix()
            source_relative = copied_path.relative_to(staging / "source").as_posix()
            rows.append(
                {
                    "source_id": f"SRC-{index:03d}",
                    "original_path": original,
                    "source_path": relative,
                    "sha256": digest,
                    "kind": kind,
                    "locator": "",
                }
            )
            hashes.append({"path": source_relative, "sha256": digest})
        write_tsv(staging / "source-register.tsv", REGISTER_FIELDS, rows)
        write_tsv(staging / "source-hashes.tsv", ["path", "sha256"], hashes)
        write_tsv(
            staging / "traceability.tsv",
            TRACE_FIELDS,
            (
                {
                    "requirement_id": f"REQ-{index:03d}",
                    "output_location": "",
                    "source_ids": "",
                    "status": "",
                    "comment": "",
                    "change_type": "",
                }
                for index in range(1, len(requirements) + 1)
            ),
        )
        write_tsv(staging / "localization-pairs.tsv", PAIR_FIELDS, [])
        (staging / "changes.patch").write_text("", encoding="utf-8")
        write_tsv(staging / "changes.tsv", ["status", "path"], [])
        write_tsv(staging / "validation.tsv", ["check", "status", "details"], [])
        (staging / "report.md").write_text("# Отчёт о задаче\n\nПроверки ещё не запускались.\n", encoding="utf-8")
        if task_type == "api-docs":
            write_tsv(staging / "api-new-endpoints.tsv", ["method", "path", "source_locator"], [])
        _write_task_toml(
            staging / "task.toml",
            task_id,
            task_type,
            goal,
            language,
            document_type,
            input_mode,
            output_type,
            deliverables,
            requirements,
        )
        if target.exists():
            target.rmdir()
        staging.rename(target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target
