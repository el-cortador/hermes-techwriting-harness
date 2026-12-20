from __future__ import annotations

from ..files import CheckResult, HarnessError, Issue, TaskContext, read_tsv, safe_relative_path

STATUSES = {"done", "not_applicable", "blocked", "conflict"}
CHANGE_TYPES = {"new", "changed", "retained"}


def check_traceability(context: TaskContext) -> CheckResult:
    name = "traceability"
    issues: list[Issue] = []
    try:
        rows = read_tsv(context.task_dir / "traceability.tsv")
        registry = read_tsv(context.task_dir / "source-register.tsv")
    except OSError as exc:
        return CheckResult(name, [Issue(name, "traceability.tsv", str(exc))])
    known_sources = {row.get("source_id", "") for row in registry}
    requirements = context.config.get("requirements", [])
    expected = [item.get("id", "") for item in requirements if isinstance(item, dict)]
    seen: dict[str, int] = {}
    for number, row in enumerate(rows, 2):
        requirement_id = row.get("requirement_id", "")
        seen[requirement_id] = seen.get(requirement_id, 0) + 1
        if requirement_id not in expected:
            issues.append(Issue(name, "traceability.tsv", f"unknown requirement_id: {requirement_id!r}", number))
        status = row.get("status", "")
        comment = row.get("comment", "")
        source_ids = [item for item in row.get("source_ids", "").split(";") if item]
        output_location = row.get("output_location", "")
        if status not in STATUSES:
            issues.append(Issue(name, "traceability.tsv", f"unsupported status: {status!r}", number))
        if status == "done":
            if not source_ids:
                issues.append(Issue(name, "traceability.tsv", "done row requires source_ids", number))
            if not output_location:
                issues.append(Issue(name, "traceability.tsv", "done row requires output_location", number))
        if status in {"not_applicable", "blocked", "conflict"} and not comment:
            issues.append(Issue(name, "traceability.tsv", f"{status} row requires comment", number))
        if status in {"blocked", "conflict"}:
            issues.append(Issue(name, "traceability.tsv", f"{status} requirement blocks finalization", number))
        for source_id in source_ids:
            if source_id not in known_sources:
                issues.append(Issue(name, "traceability.tsv", f"unknown source_id: {source_id}", number))
        change_type = row.get("change_type", "")
        if change_type and change_type not in CHANGE_TYPES:
            issues.append(Issue(name, "traceability.tsv", f"unsupported change_type: {change_type}", number))
        if context.config.get("type") == "formal-docs" and status == "done" and not change_type:
            issues.append(Issue(name, "traceability.tsv", "formal-docs done row requires change_type", number))
        if output_location:
            output_file = output_location.split("#", 1)[0]
            try:
                safe_relative_path(output_file)
            except HarnessError as exc:
                issues.append(Issue(name, "traceability.tsv", f"unsafe output_location: {exc}", number))
    for requirement_id in expected:
        if seen.get(requirement_id, 0) == 0:
            issues.append(Issue(name, "traceability.tsv", f"missing requirement: {requirement_id}"))
        elif seen[requirement_id] != 1:
            issues.append(Issue(name, "traceability.tsv", f"requirement must appear exactly once: {requirement_id}"))
    return CheckResult(name, issues)
