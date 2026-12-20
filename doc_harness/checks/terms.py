from __future__ import annotations

import re

from ..files import CheckResult, HarnessError, Issue, TaskContext, iter_files, read_tsv

FENCE_RE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE_RE = re.compile(r"`+[^`]*`+")


def _visible_line(line: str, in_fence: bool, global_rule: bool) -> tuple[str, bool]:
    stripped = line.strip()
    if FENCE_RE.match(stripped):
        return "", not in_fence
    if in_fence and global_rule:
        return "", in_fence
    if global_rule:
        line = INLINE_CODE_RE.sub("", line)
    return line, in_fence


def _contains_term(line: str, term: str, case_sensitive: bool) -> re.Match[str] | None:
    flags = 0 if case_sensitive else re.IGNORECASE
    pattern = rf"(?<![\w]){re.escape(term)}(?![\w])"
    return re.search(pattern, line, flags)


def check_terms(context: TaskContext) -> CheckResult:
    name = "terms"
    issues: list[Issue] = []
    dictionary = context.harness_root / "rules" / "terminology.tsv"
    try:
        rows = [row for row in read_tsv(dictionary) if row.get("forbidden")]
        files = [path for path in iter_files(context.task_dir / "work") if path.suffix.lower() in {".md", ".markdown", ".txt"}]
    except (OSError, HarnessError) as exc:
        return CheckResult(name, [Issue(name, "rules/terminology.tsv", str(exc))])
    language = context.config.get("language")
    document_type = context.config.get("document_type")
    task_type = context.config.get("type")
    for path in files:
        relative = path.relative_to(context.task_dir).as_posix()
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for rule in rows:
            if rule.get("language") != language:
                continue
            scope = rule.get("scope", "global")
            if scope not in {"global", document_type, task_type}:
                continue
            case_sensitive = rule.get("case_sensitive", "false").lower() == "true"
            in_fence = False
            for number, original_line in enumerate(lines, 1):
                line, in_fence = _visible_line(original_line, in_fence, scope == "global")
                match = _contains_term(line, rule["forbidden"], case_sensitive)
                if match:
                    issues.append(
                        Issue(
                            name,
                            relative,
                            f"forbidden term {match.group(0)!r}; use {rule.get('preferred', '')!r}",
                            number,
                        )
                    )
    return CheckResult(name, issues)
