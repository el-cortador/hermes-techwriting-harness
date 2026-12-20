from __future__ import annotations

import re
from urllib.parse import unquote

from ..files import CheckResult, HarnessError, Issue, TaskContext, iter_files

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HEADING_RE = re.compile(r"^#{1,6}\s+.+$")


def markdown_links(text: str) -> list[str]:
    return [match.group(1) for match in LINK_RE.finditer(text)]


def normalize_link_target(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        return raw[1 : raw.index(">")]
    return raw.split()[0] if raw.split() else ""


def check_markdown(context: TaskContext) -> CheckResult:
    name = "markdown"
    issues: list[Issue] = []
    work = context.task_dir / "work"
    document_type = context.config.get("document_type", "generic")
    required = context.document_types.get(document_type, {}).get("required_headings", [])
    try:
        files = list(iter_files(work))
    except HarnessError as exc:
        return CheckResult(name, [Issue(name, "work", str(exc))])
    for path in files:
        if path.suffix.lower() not in {".md", ".markdown"}:
            continue
        relative = path.relative_to(context.task_dir).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            issues.append(Issue(name, relative, f"file must be readable UTF-8: {exc}"))
            continue
        headings = {line.strip() for line in text.splitlines() if HEADING_RE.match(line.strip())}
        normalized_headings = {re.sub(r"\s+#+$", "", heading) for heading in headings}
        if path.relative_to(work).as_posix() in set(context.config.get("deliverables", [])):
            for heading in required:
                if heading not in normalized_headings:
                    issues.append(Issue(name, relative, f"missing required heading: {heading}"))
        for match in LINK_RE.finditer(text):
            raw_target = match.group(1)
            target = normalize_link_target(raw_target)
            if not target or target.startswith("#") or target.startswith(("http:", "https:", "mailto:")):
                continue
            target = unquote(target.split("#", 1)[0])
            if not target:
                continue
            line = text.count("\n", 0, match.start()) + 1
            try:
                if target.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", target):
                    raise HarnessError("absolute local links are not allowed")
                linked = path.parent / target
                linked.resolve(strict=False).relative_to(work.resolve())
            except (HarnessError, ValueError) as exc:
                issues.append(Issue(name, relative, f"unsafe local link {target!r}: {exc}", line))
                continue
            if not linked.exists():
                issues.append(Issue(name, relative, f"local link target does not exist: {target}", line))
    return CheckResult(name, issues)
