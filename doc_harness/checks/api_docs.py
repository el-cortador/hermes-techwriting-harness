from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from ..files import CheckResult, HarnessError, Issue, TaskContext, read_tsv, safe_join, write_tsv

HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE")
OPERATION_HEADING_RE = re.compile(r"^##\s+([A-Z]+)\s+(\S+)\s*$", re.MULTILINE)
JSON_BLOCK_RE = re.compile(r"^```json\s*\n(.*?)^```\s*$", re.MULTILINE | re.DOTALL)


def load_openapi(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as stream:
            document = yaml.safe_load(stream)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise HarnessError(f"cannot parse OpenAPI YAML {path}: {exc}") from exc
    if not isinstance(document, dict) or not isinstance(document.get("paths"), dict):
        raise HarnessError(f"OpenAPI document {path} must be a mapping with a paths mapping")
    return document


def operations(document: dict) -> dict[tuple[str, str], str]:
    result = {}
    for path, path_item in document["paths"].items():
        if not isinstance(path, str) or not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if not isinstance(method, str):
                continue
            normalized = method.upper()
            if normalized in HTTP_METHODS:
                result[(normalized, path)] = f"paths.{path}.{method.lower()}"
    return result


def new_operations(documented: dict, product: dict) -> list[dict[str, str]]:
    documented_operations = operations(documented)
    product_operations = operations(product)
    return [
        {"method": method, "path": path, "source_locator": product_operations[(method, path)]}
        for method, path in sorted(product_operations.keys() - documented_operations.keys())
    ]


def compare_files(documented_file: Path, product_file: Path) -> list[dict[str, str]]:
    return new_operations(load_openapi(documented_file), load_openapi(product_file))


def write_new_operations(path: Path, rows: list[dict[str, str]]) -> None:
    write_tsv(path, ["method", "path", "source_locator"], rows)


def _load_deliverables(context: TaskContext) -> tuple[list[tuple[Path, str]], list[Issue]]:
    documents = []
    issues = []
    for value in context.config.get("deliverables", []):
        try:
            path = safe_join(context.task_dir / "work", value)
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError, HarnessError) as exc:
            issues.append(Issue("api-docs", f"work/{value}", f"cannot read deliverable: {exc}"))
            continue
        documents.append((path, text))
    return documents, issues


def check_api_docs(context: TaskContext) -> CheckResult:
    name = "api-docs"
    issues: list[Issue] = []
    comparison = context.config.get("api_comparison")
    if not isinstance(comparison, dict) or not comparison.get("documented_file") or not comparison.get("product_file"):
        return CheckResult(name, [Issue(name, "task.toml", "api_comparison requires documented_file and product_file")])
    try:
        documented_path = safe_join(context.task_dir / "source", comparison["documented_file"])
        product_path = safe_join(context.task_dir / "source", comparison["product_file"])
        expected = compare_files(documented_path, product_path)
        actual = read_tsv(context.task_dir / "api-new-endpoints.tsv")
    except (HarnessError, OSError) as exc:
        return CheckResult(name, [Issue(name, "api-new-endpoints.tsv", str(exc))])

    normalized_actual = [
        {"method": row.get("method", ""), "path": row.get("path", ""), "source_locator": row.get("source_locator", "")}
        for row in actual
    ]
    if normalized_actual != expected:
        issues.append(
            Issue(
                name,
                "api-new-endpoints.tsv",
                f"operation list differs from source comparison; expected {expected!r}, got {normalized_actual!r}",
            )
        )

    documents, read_issues = _load_deliverables(context)
    issues.extend(read_issues)
    headings: list[tuple[str, str, Path, int]] = []
    expected_pairs = {(row["method"], row["path"]) for row in expected}
    for path, text in documents:
        for match in OPERATION_HEADING_RE.finditer(text):
            pair = (match.group(1), match.group(2))
            headings.append((pair[0], pair[1], path, text.count("\n", 0, match.start()) + 1))
            if pair not in expected_pairs:
                issues.append(Issue(name, path.relative_to(context.task_dir).as_posix(), f"operation is not new: {pair[0]} {pair[1]}", headings[-1][3]))
        for match in JSON_BLOCK_RE.finditer(text):
            block_line = text.count("\n", 0, match.start(1)) + 1
            try:
                json.loads(match.group(1))
            except json.JSONDecodeError as exc:
                issues.append(Issue(name, path.relative_to(context.task_dir).as_posix(), f"invalid JSON fenced block: {exc.msg}", block_line + exc.lineno - 1))

    for row in expected:
        pair = (row["method"], row["path"])
        count = sum(1 for method, path, _, _ in headings if (method, path) == pair)
        if count != 1:
            issues.append(Issue(name, "work", f"new operation must be documented exactly once: {pair[0]} {pair[1]}; found {count}"))
    if not expected:
        message_re = re.compile(r"нов(?:ые|ых)\s+эндпоинт(?:ы|ов)\s+не\s+обнаружен", re.IGNORECASE)
        if documents and not any(message_re.search(text) for _, text in documents):
            issues.append(Issue(name, "work", "deliverable must explicitly state that no new endpoints were found"))

    try:
        registry = read_tsv(context.task_dir / "source-register.tsv")
        traceability = read_tsv(context.task_dir / "traceability.tsv")
        product_ids = {row["source_id"] for row in registry if row.get("source_path") == f"source/{comparison['product_file']}"}
        linked_locations = {
            row.get("output_location", "")
            for row in traceability
            if row.get("status") == "done" and product_ids.intersection(row.get("source_ids", "").split(";"))
        }
        deliverable_names = context.config.get("deliverables", [])
        for operation in expected:
            slug = re.sub(r"[\s_]+", "-", re.sub(r"[^\w\- ]", "", f"{operation['method']} {operation['path']}".lower())).strip("-")
            if not any(location.endswith(f"#{slug}") and location.split("#", 1)[0] in deliverable_names for location in linked_locations):
                issues.append(Issue(name, "traceability.tsv", f"new operation {operation['method']} {operation['path']} requires a done output_location linked to product_file"))
    except OSError as exc:
        issues.append(Issue(name, "traceability.tsv", str(exc)))
    return CheckResult(name, issues)
