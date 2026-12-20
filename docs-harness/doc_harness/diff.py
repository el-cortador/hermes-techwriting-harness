from __future__ import annotations

import difflib
from pathlib import Path

from .files import HarnessError, iter_files, sha256_file, write_tsv


def _text_or_none(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def generate_diff(task_dir: str | Path) -> tuple[Path, Path]:
    task_dir = Path(task_dir).resolve()
    source = task_dir / "source"
    work = task_dir / "work"
    if not source.is_dir() or not work.is_dir():
        raise HarnessError(f"task must contain source/ and work/: {task_dir}")
    source_files = {path.relative_to(source).as_posix(): path for path in iter_files(source)}
    work_files = {path.relative_to(work).as_posix(): path for path in iter_files(work)}
    changes = []
    patch = []
    for relative in sorted(source_files.keys() | work_files.keys()):
        original = source_files.get(relative)
        current = work_files.get(relative)
        if original and current and sha256_file(original) == sha256_file(current):
            continue
        original_text = _text_or_none(original) if original else ""
        current_text = _text_or_none(current) if current else ""
        if original_text is None or current_text is None:
            changes.append({"status": "binary", "path": relative})
            continue
        if original is None:
            status = "added"
        elif current is None:
            status = "deleted"
        else:
            status = "modified"
        changes.append({"status": status, "path": relative})
        patch.extend(
            difflib.unified_diff(
                original_text.splitlines(keepends=True),
                current_text.splitlines(keepends=True),
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
            )
        )
        if original_text and not original_text.endswith("\n"):
            patch.append("\n\\ No newline at end of file\n")
        if current_text and not current_text.endswith("\n"):
            patch.append("\n\\ No newline at end of file\n")
    patch_path = task_dir / "changes.patch"
    changes_path = task_dir / "changes.tsv"
    patch_path.write_text("".join(patch), encoding="utf-8")
    write_tsv(changes_path, ["status", "path"], changes)
    return patch_path, changes_path
