from __future__ import annotations

import tomllib
from pathlib import Path

from ..files import CheckResult, Issue, TaskContext, default_harness_root


def load_context(task_dir: Path, harness_root: Path | None = None) -> TaskContext:
    task_dir = task_dir.resolve()
    harness_root = (harness_root or default_harness_root()).resolve()
    with (task_dir / "task.toml").open("rb") as stream:
        config = tomllib.load(stream)
    with (harness_root / "harness.toml").open("rb") as stream:
        harness_config = tomllib.load(stream)
    with (harness_root / "rules" / "document-types.toml").open("rb") as stream:
        document_types = tomllib.load(stream)
    return TaskContext(task_dir, harness_root, config, harness_config, document_types)


def run_checks(task_dir: Path, harness_root: Path | None = None) -> list[CheckResult]:
    try:
        context = load_context(task_dir, harness_root)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [CheckResult("task", [Issue("task", "task.toml", f"cannot load task: {exc}")])]

    from .localization import check_localization
    from .markdown import check_markdown
    from .task import check_source_integrity, check_task
    from .terms import check_terms
    from .traceability import check_traceability

    results = [check_task(context), check_source_integrity(context)]
    results.append(check_markdown(context))
    results.append(check_terms(context))
    results.append(check_localization(context))
    results.append(check_traceability(context))

    task_type = context.config.get("type")
    if task_type == "api-docs" and context.config.get("input_mode") == "openapi_pair":
        from .api_docs import check_api_docs

        results.append(check_api_docs(context))
    elif task_type == "release-notes":
        from .release_notes import check_release_notes

        results.append(check_release_notes(context))
    elif task_type == "formal-docs":
        from .formal_docs import check_formal_docs

        results.append(check_formal_docs(context))
    return results


def format_issues(results: list[CheckResult]) -> str:
    return "\n".join(str(issue) for result in results for issue in result.issues)
