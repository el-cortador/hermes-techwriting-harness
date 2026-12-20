from __future__ import annotations

import re
from collections import Counter

from ..files import CheckResult, HarnessError, Issue, TaskContext, read_tsv, safe_join, safe_relative_path

INPUT_ROLES = ("user_guide", "admin_guide", "previous_specification", "previous_test_program", "previous_pilot_plan")
OUTPUT_ROLES = ("specification", "test_program", "pilot_plan")
OUTPUT_TYPES = {
    "specification": "formal-specification",
    "test_program": "formal-test-program",
    "pilot_plan": "formal-pilot-plan",
}
PREVIOUS_FOR_OUTPUT = {
    "specification": "previous_specification",
    "test_program": "previous_test_program",
    "pilot_plan": "previous_pilot_plan",
}


def check_formal_docs(context: TaskContext) -> CheckResult:
    name = "formal-docs"
    issues: list[Issue] = []
    inputs = context.config.get("formal_documents")
    outputs = context.config.get("formal_outputs")
    if not isinstance(inputs, dict):
        inputs = {}
    if not isinstance(outputs, dict):
        outputs = {}
    for role in INPUT_ROLES:
        if not inputs.get(role):
            issues.append(Issue(name, "task.toml", f"missing formal_documents.{role}"))
    for role in OUTPUT_ROLES:
        if not outputs.get(role):
            issues.append(Issue(name, "task.toml", f"missing formal_outputs.{role}"))
    if issues:
        return CheckResult(name, issues)

    input_paths = {}
    for role in INPUT_ROLES:
        value = inputs[role]
        try:
            safe_relative_path(value)
            path = safe_join(context.task_dir / "source", value)
        except HarnessError as exc:
            issues.append(Issue(name, "task.toml", f"unsafe formal input {role}: {exc}"))
            continue
        input_paths[role] = value
        if not path.is_file() or path.stat().st_size == 0:
            issues.append(Issue(name, f"source/{value}", f"formal input {role} is missing or empty"))

    deliverables = set(context.config.get("deliverables", []))
    output_texts = {}
    for role in OUTPUT_ROLES:
        value = outputs[role]
        try:
            safe_relative_path(value)
            path = safe_join(context.task_dir / "work", value)
        except HarnessError as exc:
            issues.append(Issue(name, "task.toml", f"unsafe formal output {role}: {exc}"))
            continue
        if value not in deliverables:
            issues.append(Issue(name, "task.toml", f"formal output is absent from deliverables: {value}"))
        if not value.startswith("formal/"):
            issues.append(Issue(name, "task.toml", f"formal output must be in work/formal/: {value}"))
        if value in {inputs.get(previous) for previous in INPUT_ROLES if previous.startswith("previous_")}:
            issues.append(Issue(name, "task.toml", f"formal output overwrites a previous document copy: {value}"))
        if not path.is_file() or path.stat().st_size == 0:
            issues.append(Issue(name, f"work/{value}", f"formal output {role} is missing or empty"))
            continue
        try:
            output_texts[role] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            issues.append(Issue(name, f"work/{value}", f"cannot read formal output: {exc}"))

    try:
        registry = read_tsv(context.task_dir / "source-register.tsv")
        traceability = read_tsv(context.task_dir / "traceability.tsv")
    except OSError as exc:
        issues.append(Issue(name, "traceability.tsv", str(exc)))
        return CheckResult(name, issues)
    source_paths = {row["source_id"]: row.get("source_path", "") for row in registry}
    source_kinds = {row["source_id"]: row.get("kind", "") for row in registry}
    guide_paths = {f"source/{inputs['user_guide']}", f"source/{inputs['admin_guide']}"}

    for role, text in output_texts.items():
        value = outputs[role]
        document_type = context.document_types.get(OUTPUT_TYPES[role], {})
        headings = {line.strip() for line in text.splitlines() if re.match(r"^#{1,6}\s+", line)}
        for heading in document_type.get("required_headings", []):
            if heading not in headings:
                issues.append(Issue(name, f"work/{value}", f"missing required heading: {heading}"))
        rows = [row for row in traceability if row.get("output_location", "").split("#", 1)[0] == value]
        if not rows:
            issues.append(Issue(name, "traceability.tsv", f"formal output has no traceability rows: {value}"))
        for row in rows:
            if row.get("status") != "done":
                continue
            source_ids = [item for item in row.get("source_ids", "").split(";") if item]
            change_type = row.get("change_type", "")
            if change_type in {"new", "changed"} and not any(source_paths.get(item) in guide_paths for item in source_ids):
                issues.append(Issue(name, "traceability.tsv", f"{change_type} content in {value} requires a new-version guide source"))
            if change_type == "retained":
                previous_path = f"source/{inputs[PREVIOUS_FOR_OUTPUT[role]]}"
                if not any(source_paths.get(item) == previous_path or (source_kinds.get(item) == "task" and source_paths.get(item) not in guide_paths) for item in source_ids):
                    issues.append(Issue(name, "traceability.tsv", f"retained content in {value} requires its previous formal document or an explicit task source"))
        pattern = document_type.get("requirement_id_pattern") or document_type.get("test_id_pattern")
        if pattern:
            identifiers = re.findall(pattern, text)
            duplicates = sorted(item for item, count in Counter(identifiers).items() if count > 1)
            if duplicates:
                issues.append(Issue(name, f"work/{value}", f"duplicate requirement or test identifiers: {', '.join(duplicates)}"))
    return CheckResult(name, issues)
