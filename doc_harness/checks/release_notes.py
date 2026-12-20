from __future__ import annotations

import re
from pathlib import Path

from ..files import CheckResult, HarnessError, Issue, TaskContext, read_tsv, safe_join

H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
H3_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
BULLET_RE = re.compile(r"^-\s+(.+?)\s*$", re.MULTILINE)
USER_EFFECT = "**Что изменилось для пользователя:**"


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^\w\- ]", "", value, flags=re.UNICODE)
    return re.sub(r"[\s_]+", "-", value).strip("-")


def _sections(text: str) -> list[tuple[str, int, int, int]]:
    matches = list(H2_RE.finditer(text))
    return [
        (match.group(1), match.end(), matches[index + 1].start() if index + 1 < len(matches) else len(text), match.start())
        for index, match in enumerate(matches)
    ]


def _section(text: str, title: str) -> str:
    for name, start, end, _ in _sections(text):
        if name == title:
            return text[start:end]
    return ""


def _feature_parts(section: str) -> list[tuple[str, str]]:
    matches = list(H3_RE.finditer(section))
    return [
        (match.group(1), section[match.end() : matches[index + 1].start() if index + 1 < len(matches) else len(section)])
        for index, match in enumerate(matches)
    ]


def check_release_notes(context: TaskContext) -> CheckResult:
    name = "release-notes"
    issues: list[Issue] = []
    try:
        registry = read_tsv(context.task_dir / "source-register.tsv")
        traceability = read_tsv(context.task_dir / "traceability.tsv")
        task_sources = {row["source_id"] for row in registry if row.get("kind") == "task"}
    except OSError as exc:
        return CheckResult(name, [Issue(name, "traceability.tsv", str(exc))])
    jira_pattern = context.harness_config.get("jira_key_regex", r"\b[A-Z][A-Z0-9]+-\d+\b")
    try:
        jira_re = re.compile(jira_pattern)
    except re.error as exc:
        return CheckResult(name, [Issue(name, "harness.toml", f"invalid jira_key_regex: {exc}")])

    for value in context.config.get("deliverables", []):
        try:
            path = safe_join(context.task_dir / "work", value)
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError, HarnessError) as exc:
            issues.append(Issue(name, f"work/{value}", f"cannot read deliverable: {exc}"))
            continue
        relative = path.relative_to(context.task_dir).as_posix()
        required = context.document_types.get("release-notes", {}).get("required_headings", [])
        headings = {match.group(0) for match in re.finditer(r"^#{1,2}\s+.+$", text, re.MULTILINE)}
        for heading in required:
            if heading not in headings:
                issues.append(Issue(name, relative, f"missing required release notes heading: {heading}"))

        summary = [item.strip().rstrip(".") for item in BULLET_RE.findall(_section(text, "Сводка"))]
        features = _feature_parts(_section(text, "Что нового"))
        feature_titles = [title.strip() for title, _ in features]
        if summary != feature_titles:
            issues.append(Issue(name, relative, f"summary items differ from feature headings; expected {feature_titles!r}, got {summary!r}"))
        for title, body in features:
            if USER_EFFECT not in body:
                issues.append(Issue(name, relative, f"feature {title!r} lacks {USER_EFFECT}"))
            if not body.split(USER_EFFECT, 1)[0].strip():
                issues.append(Issue(name, relative, f"feature {title!r} lacks a description"))
            expected_location = f"{value}#{slugify(title)}"
            linked = any(
                row.get("status") == "done"
                and row.get("output_location", "") == expected_location
                and task_sources.intersection(row.get("source_ids", "").split(";"))
                for row in traceability
            )
            if not linked:
                issues.append(Issue(name, "traceability.tsv", f"feature {title!r} is not linked to a Jira source at {expected_location}"))

        improvements = BULLET_RE.findall(_section(text, "Улучшения"))
        if improvements:
            linked_count = sum(
                1
                for row in traceability
                if row.get("status") == "done"
                and row.get("output_location", "") == f"{value}#улучшения"
                and task_sources.intersection(row.get("source_ids", "").split(";"))
            )
            if linked_count < len(improvements):
                issues.append(Issue(name, "traceability.tsv", "each improvement bullet requires a Jira-linked traceability row"))

        for match in jira_re.finditer(text):
            issues.append(Issue(name, relative, f"Jira key is not allowed in release notes: {match.group(0)}", text.count("\n", 0, match.start()) + 1))
        for match in re.finditer(r"^#{1,6}\s+(Added|Changed|Fixed|Removed)\b", text, re.MULTILINE | re.IGNORECASE):
            issues.append(Issue(name, relative, f"changelog category is not allowed: {match.group(1)}", text.count("\n", 0, match.start()) + 1))
    return CheckResult(name, issues)
