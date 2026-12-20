from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .checks.common import format_issues, run_checks
from .diff import generate_diff
from .files import CheckResult, HarnessError, write_tsv


def _validation_rows(results: list[CheckResult]) -> list[dict[str, str]]:
    return [
        {
            "check": result.name,
            "status": result.status,
            "details": " | ".join(str(issue) for issue in result.issues),
        }
        for result in results
    ]


def finalize_task(task_dir: str | Path, *, harness_root: str | os.PathLike[str] | None = None) -> list[CheckResult]:
    task_dir = Path(task_dir).resolve()
    results = run_checks(task_dir, Path(harness_root) if harness_root else None)
    if any(result.issues for result in results):
        return results

    generate_diff(task_dir)
    output = task_dir / "output"
    work = task_dir / "work"
    staging = Path(tempfile.mkdtemp(prefix=".output-", dir=task_dir))
    backup = task_dir / f".output-backup-{os.getpid()}"
    try:
        shutil.copytree(work, staging, dirs_exist_ok=True)
        write_tsv(task_dir / "validation.tsv", ["check", "status", "details"], _validation_rows(results))
        if backup.exists():
            raise HarnessError(f"temporary backup path already exists: {backup}")
        if output.exists():
            output.rename(backup)
        try:
            staging.rename(output)
        except Exception:
            if backup.exists() and not output.exists():
                backup.rename(output)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        report = task_dir / "report.md"
        report.write_text(
            "# Отчёт о задаче\n\nВсе применимые проверки пройдены. Фактические результаты записаны в `validation.tsv`.\n",
            encoding="utf-8",
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return results
