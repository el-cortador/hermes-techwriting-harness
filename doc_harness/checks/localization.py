from __future__ import annotations

import re
from collections import Counter

from ..files import CheckResult, HarnessError, Issue, TaskContext, read_tsv, safe_join
from .markdown import markdown_links, normalize_link_target

PLACEHOLDER_RE = re.compile(r"\{\{[A-Za-z_][A-Za-z0-9_]*\}\}|\{[A-Za-z_][A-Za-z0-9_]*\}|%\([A-Za-z_][A-Za-z0-9_]*\)s|%[sd]")
INLINE_RE = re.compile(r"(`+)(.*?)\1")


def _counter(pattern: re.Pattern[str], text: str) -> Counter[str]:
    return Counter(match.group(0) for match in pattern.finditer(text))


def _link_counter(text: str) -> Counter[str]:
    targets = [normalize_link_target(raw).split("#", 1)[0] for raw in markdown_links(text)]
    return Counter(target for target in targets if target and not target.startswith(("http:", "https:", "mailto:", "#")))


def check_localization(context: TaskContext) -> CheckResult:
    name = "localization"
    issues: list[Issue] = []
    path = context.task_dir / "localization-pairs.tsv"
    try:
        rows = read_tsv(path)
    except OSError as exc:
        return CheckResult(name, [Issue(name, "localization-pairs.tsv", str(exc))])
    if context.config.get("type") == "localize" and not rows:
        issues.append(Issue(name, "localization-pairs.tsv", "localization task requires at least one pair"))
    for index, row in enumerate(rows, 2):
        source_value = row.get("source_file", "")
        target_value = row.get("target_file", "")
        try:
            source = safe_join(context.task_dir / "work", source_value)
            target = safe_join(context.task_dir / "work", target_value)
        except HarnessError as exc:
            issues.append(Issue(name, "localization-pairs.tsv", str(exc), index))
            continue
        if not source.is_file() or not target.is_file():
            issues.append(Issue(name, "localization-pairs.tsv", f"both files must exist: {source_value}, {target_value}", index))
            continue
        try:
            source_text = source.read_text(encoding="utf-8")
            target_text = target.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            issues.append(Issue(name, "localization-pairs.tsv", f"pair must be UTF-8 text: {exc}", index))
            continue
        location = f"work/{source_value} -> work/{target_value}"
        source_placeholders = _counter(PLACEHOLDER_RE, source_text)
        target_placeholders = _counter(PLACEHOLDER_RE, target_text)
        if source_placeholders != target_placeholders:
            issues.append(Issue(name, location, f"placeholder mismatch: {source_placeholders!r} != {target_placeholders!r}"))
        source_inline = Counter(match.group(2) for match in INLINE_RE.finditer(source_text))
        target_inline = Counter(match.group(2) for match in INLINE_RE.finditer(target_text))
        if source_inline != target_inline:
            issues.append(Issue(name, location, "inline code content or multiplicity differs"))
        source_links = _link_counter(source_text)
        target_links = _link_counter(target_text)
        if any(target_links[item] < count for item, count in source_links.items()):
            issues.append(Issue(name, location, "Markdown images or local links disappeared from target"))
        if source_text.strip() and not target_text.strip():
            issues.append(Issue(name, location, "target is empty while source is non-empty"))
    return CheckResult(name, issues)
