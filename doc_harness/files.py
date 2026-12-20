from __future__ import annotations

import csv
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable


class HarnessError(Exception):
    pass


@dataclass(frozen=True)
class Issue:
    check: str
    file: str
    message: str
    line: int | None = None

    def __str__(self) -> str:
        location = self.file or "<task>"
        if self.line is not None:
            location += f":{self.line}"
        return f"[{self.check}] {location}: {self.message}"


@dataclass
class CheckResult:
    name: str
    issues: list[Issue] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "failed" if self.issues else "passed"


@dataclass(frozen=True)
class TaskContext:
    task_dir: Path
    harness_root: Path
    config: dict
    harness_config: dict
    document_types: dict


def default_harness_root() -> Path:
    return Path(__file__).resolve().parent.parent


def display_path(path: Path, task_dir: Path) -> str:
    try:
        return path.relative_to(task_dir).as_posix()
    except ValueError:
        return str(path)


def safe_relative_path(value: str, *, allow_empty: bool = False) -> PurePosixPath:
    if not isinstance(value, str) or not value:
        if allow_empty and value == "":
            return PurePosixPath()
        raise HarnessError("path must be a non-empty string")
    if "\\" in value:
        raise HarnessError(f"path must use forward slashes: {value!r}")
    if PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute():
        raise HarnessError(f"absolute path is not allowed: {value!r}")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise HarnessError(f"unsafe relative path: {value!r}")
    return PurePosixPath(value)


def safe_join(root: Path, value: str) -> Path:
    relative = safe_relative_path(value)
    root = root.resolve()
    candidate = root.joinpath(*relative.parts)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise HarnessError(f"symbolic links are not allowed: {current}")
    try:
        candidate.resolve(strict=False).relative_to(root)
    except ValueError as exc:
        raise HarnessError(f"path escapes allowed directory: {value!r}") from exc
    return candidate


def iter_tree(root: Path) -> Iterable[Path]:
    if not root.exists():
        return
    with os.scandir(root) as entries:
        sorted_entries = sorted(entries, key=lambda entry: entry.name)
    for entry in sorted_entries:
        path = Path(entry.path)
        if entry.is_symlink():
            raise HarnessError(f"symbolic links are not allowed: {path}")
        if entry.is_dir(follow_symlinks=False):
            yield path
            yield from iter_tree(path)
        elif entry.is_file(follow_symlinks=False):
            yield path


def iter_files(root: Path) -> Iterable[Path]:
    for path in iter_tree(root):
        if path.is_file():
            yield path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_tsv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=fieldnames,
            delimiter="\t",
            lineterminator="\n",
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)
