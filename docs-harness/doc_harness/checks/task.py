from __future__ import annotations

from pathlib import Path

from ..files import (
    CheckResult,
    HarnessError,
    Issue,
    TaskContext,
    iter_files,
    read_tsv,
    safe_join,
    safe_relative_path,
    sha256_file,
)
from ..tasks import SUPPORTED_TYPES

REQUIRED_FIELDS = [
    "id",
    "type",
    "language",
    "output_format",
    "goal",
    "document_type",
    "input_mode",
    "output_type",
    "audience",
    "detail_level",
    "allow_network",
    "allow_original_writes",
    "deliverables",
    "requirements",
]

ALLOWED_COMBINATIONS = {
    "create": ({"text", "file"}, {"document"}),
    "edit": ({"text", "file"}, {"document"}),
    "review": ({"text", "file"}, {"document"}),
    "localize": ({"text", "file"}, {"document"}),
    "specification": ({"text", "file"}, {"document"}),
    "spec2doc": ({"text", "file"}, {"document"}),
    "api-docs": ({"openapi_pair"}, {"document"}),
    "ui-guide": ({"screenshot", "figma_export"}, {"document"}),
    "release-notes": ({"jira_export"}, {"release_notes"}),
    "formal-docs": ({"formal_documents"}, {"document"}),
}


def _issue(name: str, file: str, message: str, line: int | None = None) -> Issue:
    return Issue(name, file, message, line)


def check_task(context: TaskContext) -> CheckResult:
    name = "task"
    issues: list[Issue] = []
    config = context.config
    for field in REQUIRED_FIELDS:
        if field not in config or config[field] is None or config[field] == "":
            issues.append(_issue(name, "task.toml", f"missing required field: {field}"))

    task_type = config.get("type")
    if task_type not in SUPPORTED_TYPES:
        issues.append(_issue(name, "task.toml", f"unsupported task type: {task_type!r}"))
    elif config.get("input_mode") not in ALLOWED_COMBINATIONS[task_type][0] or config.get("output_type") not in ALLOWED_COMBINATIONS[task_type][1]:
        issues.append(
            _issue(
                name,
                "task.toml",
                f"invalid combination: type={task_type!r}, input_mode={config.get('input_mode')!r}, output_type={config.get('output_type')!r}",
            )
        )
    if config.get("language") not in {"ru", "en"}:
        issues.append(_issue(name, "task.toml", "language must be 'ru' or 'en'"))
    if config.get("output_format") != "markdown":
        issues.append(_issue(name, "task.toml", "output_format must be 'markdown'"))
    if config.get("detail_level") not in {"brief", "standard", "detailed"}:
        issues.append(_issue(name, "task.toml", "unsupported detail_level"))
    if config.get("allow_network") is not False or config.get("allow_original_writes") is not False:
        issues.append(_issue(name, "task.toml", "allow_network and allow_original_writes must be false"))
    if config.get("document_type") not in context.document_types:
        issues.append(_issue(name, "task.toml", f"unknown document_type: {config.get('document_type')!r}"))

    requirements = config.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        issues.append(_issue(name, "task.toml", "requirements must be a non-empty array of tables"))
        requirements = []
    requirement_ids = []
    for index, requirement in enumerate(requirements):
        if not isinstance(requirement, dict) or not requirement.get("id") or not requirement.get("text"):
            issues.append(_issue(name, "task.toml", f"requirement #{index + 1} must have id and text"))
        else:
            requirement_ids.append(requirement["id"])
    duplicates = sorted({item for item in requirement_ids if requirement_ids.count(item) > 1})
    if duplicates:
        issues.append(_issue(name, "task.toml", f"duplicate requirement ids: {', '.join(duplicates)}"))

    deliverables = config.get("deliverables")
    if not isinstance(deliverables, list) or not deliverables:
        issues.append(_issue(name, "task.toml", "deliverables must be a non-empty array"))
        deliverables = []
    work = context.task_dir / "work"
    for value in deliverables:
        if not isinstance(value, str):
            issues.append(_issue(name, "task.toml", "deliverable paths must be strings"))
            continue
        try:
            safe_relative_path(value)
            path = safe_join(work, value)
        except HarnessError as exc:
            issues.append(_issue(name, "task.toml", f"unsafe deliverable {value!r}: {exc}"))
            continue
        if not path.is_file():
            issues.append(_issue(name, str(path), "deliverable does not exist in work/"))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for marker in ("[PLACEHOLDER:", "[Уточнить:"):
            if marker in text:
                line = text[: text.index(marker)].count("\n") + 1
                issues.append(_issue(name, f"work/{value}", f"unclosed working marker {marker!r} blocks finalization", line))

    for directory_name in ("source", "work"):
        try:
            list(iter_files(context.task_dir / directory_name))
        except HarnessError as exc:
            issues.append(_issue(name, directory_name, str(exc)))

    if task_type == "review":
        issues.extend(_check_review(context, deliverables))
    if task_type == "ui-guide":
        issues.extend(_check_ui_sources(context))
    return CheckResult(name, issues)


def _check_review(context: TaskContext, deliverables: list[str]) -> list[Issue]:
    issues = []
    source = context.task_dir / "source"
    work = context.task_dir / "work"
    deliverable_set = set(deliverables)
    try:
        source_files = {path.relative_to(source).as_posix(): path for path in iter_files(source)}
        work_files = {path.relative_to(work).as_posix(): path for path in iter_files(work)}
        for relative, original in source_files.items():
            current = work_files.get(relative)
            if current is None:
                issues.append(_issue("review", f"work/{relative}", "source copy was removed; review results must be separate"))
            elif sha256_file(original) != sha256_file(current):
                issues.append(_issue("review", f"work/{relative}", "source copy was modified; review results must be separate"))
        for relative in work_files.keys() - source_files.keys():
            if relative not in deliverable_set:
                issues.append(_issue("review", f"work/{relative}", "only declared review deliverables may be added"))
        for relative in deliverable_set & source_files.keys():
            issues.append(_issue("review", f"work/{relative}", "review deliverable must not overwrite a source copy"))
    except (OSError, HarnessError) as exc:
        issues.append(_issue("review", "work", str(exc)))
    return issues


def _check_ui_sources(context: TaskContext) -> list[Issue]:
    try:
        rows = read_tsv(context.task_dir / "source-register.tsv")
    except OSError as exc:
        return [_issue("ui-guide", "source-register.tsv", str(exc))]
    if not any(row.get("kind") in {"image", "figma"} for row in rows):
        return [_issue("ui-guide", "source-register.tsv", "at least one image or figma source is required")]
    return []


def check_source_integrity(context: TaskContext) -> CheckResult:
    name = "source"
    issues: list[Issue] = []
    source = context.task_dir / "source"
    try:
        expected_rows = read_tsv(context.task_dir / "source-hashes.tsv")
        expected = {row["path"]: row["sha256"] for row in expected_rows}
        if len(expected) != len(expected_rows):
            issues.append(_issue(name, "source-hashes.tsv", "duplicate paths in source hash registry"))
        actual_paths = list(iter_files(source))
        actual = {path.relative_to(source).as_posix(): path for path in actual_paths}
        for relative in sorted(expected.keys() - actual.keys()):
            issues.append(_issue(name, f"source/{relative}", "file was deleted from source/"))
        for relative in sorted(actual.keys() - expected.keys()):
            issues.append(_issue(name, f"source/{relative}", "unexpected file was added to source/"))
        for relative in sorted(expected.keys() & actual.keys()):
            safe_relative_path(relative)
            if sha256_file(actual[relative]) != expected[relative]:
                issues.append(_issue(name, f"source/{relative}", "SHA-256 differs from the registered source hash"))
    except (OSError, KeyError, HarnessError) as exc:
        issues.append(_issue(name, "source-hashes.tsv", f"cannot verify source integrity: {exc}"))
    return CheckResult(name, issues)
