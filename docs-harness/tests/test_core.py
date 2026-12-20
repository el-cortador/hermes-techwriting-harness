from __future__ import annotations

import csv
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doc_harness.checks.common import format_issues, run_checks
from doc_harness.diff import generate_diff
from doc_harness.files import HarnessError, write_tsv
from doc_harness.finalize import finalize_task
from doc_harness.tasks import SUPPORTED_TYPES, new_task


class HarnessTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.harness = self.root / "harness"
        (self.harness / "rules").mkdir(parents=True)
        (self.harness / "harness.toml").write_text('tasks_root = "tasks"\nsource_excludes = [".git", "output"]\n', encoding="utf-8")
        shutil.copy2(Path(__file__).parents[1] / "rules" / "document-types.toml", self.harness / "rules" / "document-types.toml")
        (self.harness / "rules" / "terminology.tsv").write_text(
            "language\tpreferred\tforbidden\tcase_sensitive\tscope\n", encoding="utf-8"
        )
        self.source = self.root / "original"
        self.source.mkdir()
        (self.source / "existing.md").write_text("# Исходный документ\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def make_task(self, task_id: str = "demo", task_type: str = "edit", **kwargs) -> Path:
        return new_task(
            task_id,
            task_type,
            "Обновить документ",
            "ru",
            [self.source],
            harness_root=self.harness,
            **kwargs,
        )

    def complete_task(self, task: Path, text: str = "# Готовый документ\n", deliverable: str = "document.md") -> None:
        output = task / "work" / deliverable
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        write_tsv(
            task / "traceability.tsv",
            ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"],
            [{"requirement_id": "REQ-001", "output_location": deliverable, "source_ids": "SRC-001", "status": "done", "comment": "", "change_type": ""}],
        )

    def issues(self, task: Path) -> str:
        return format_issues(run_checks(task, self.harness))

    def assert_valid(self, task: Path) -> None:
        self.assertEqual("", self.issues(task))

    def test_new_copies_files_directories_hidden_and_empty(self) -> None:
        nested = self.source / "nested"
        nested.mkdir()
        (nested / "file.txt").write_text("text", encoding="utf-8")
        (self.source / ".hidden").write_text("hidden", encoding="utf-8")
        (self.source / "empty").mkdir()
        (self.source / ".git").mkdir()
        (self.source / ".git" / "config").write_text("secret", encoding="utf-8")
        (self.source / "output").mkdir()
        (self.source / "output" / "old.md").write_text("old", encoding="utf-8")
        task = self.make_task()
        self.assertEqual("text", (task / "work/original/nested/file.txt").read_text(encoding="utf-8"))
        self.assertTrue((task / "source/original/.hidden").is_file())
        self.assertTrue((task / "source/original/empty").is_dir())
        self.assertFalse((task / "source/original/.git").exists())
        self.assertFalse((task / "source/original/output").exists())

    def test_full_cycle_preserves_originals(self) -> None:
        before = {path.relative_to(self.source): path.read_bytes() for path in self.source.rglob("*") if path.is_file()}
        task = self.make_task()
        self.complete_task(task)
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results))
        after = {path.relative_to(self.source): path.read_bytes() for path in self.source.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_source_hash_change_is_detected(self) -> None:
        task = self.make_task()
        (task / "source/original/existing.md").write_text("changed", encoding="utf-8")
        self.assertIn("SHA-256", self.issues(task))

    def test_source_deletion_and_addition_are_detected(self) -> None:
        for operation in ("delete", "add"):
            with self.subTest(operation=operation):
                task = self.make_task(operation)
                if operation == "delete":
                    (task / "source/original/existing.md").unlink()
                    self.assertIn("deleted", self.issues(task))
                else:
                    (task / "source/original/new.md").write_text("new", encoding="utf-8")
                    self.assertIn("unexpected file", self.issues(task))

    def test_duplicate_task_id_is_rejected(self) -> None:
        self.make_task()
        with self.assertRaises(HarnessError):
            self.make_task()

    def test_unsafe_task_ids_are_rejected(self) -> None:
        for task_id in (".", "..", "../bad", "a/b", "a\\b", "CON"):
            with self.subTest(task_id=task_id), self.assertRaises(HarnessError):
                self.make_task(task_id)

    def test_unsafe_deliverable_is_rejected(self) -> None:
        for deliverable in ("../outside.md", "/absolute.md", "C:/outside.md"):
            with self.subTest(deliverable=deliverable), self.assertRaises(HarnessError):
                self.make_task(deliverables=[deliverable])

    def test_broken_relative_link_blocks_check(self) -> None:
        task = self.make_task()
        self.complete_task(task, "# Документ\n\n[Отсутствует](missing.md)\n")
        self.assertIn("does not exist", self.issues(task))

    def test_external_link_does_not_use_network(self) -> None:
        task = self.make_task()
        self.complete_task(task, "# Документ\n\n[Внешняя](https://example.com) [Почта](mailto:a@example.com) [Якорь](#раздел)\n")
        with patch("urllib.request.urlopen", side_effect=AssertionError("network access")) as request:
            self.assert_valid(task)
        request.assert_not_called()

    def test_missing_required_heading_blocks_check(self) -> None:
        task = self.make_task(document_type="specification")
        self.complete_task(task)
        self.assertIn("missing required heading", self.issues(task))

    def test_forbidden_term_reports_file_line_and_replacement(self) -> None:
        (self.harness / "rules/terminology.tsv").write_text(
            "language\tpreferred\tforbidden\tcase_sensitive\tscope\nru\tучётная запись\tаккаунт\tfalse\tglobal\n", encoding="utf-8"
        )
        task = self.make_task()
        self.complete_task(task, "# Документ\n\nСоздайте аккаунт.\n")
        message = self.issues(task)
        self.assertIn("work/document.md:3", message)
        self.assertIn("аккаунт", message)
        self.assertIn("учётная запись", message)

    def test_terms_in_code_and_inside_words_are_ignored(self) -> None:
        (self.harness / "rules/terminology.tsv").write_text(
            "language\tpreferred\tforbidden\tcase_sensitive\tscope\nru\tучётная запись\tаккаунт\tfalse\tglobal\n", encoding="utf-8"
        )
        task = self.make_task()
        self.complete_task(task, "# Документ\n\n```text\nаккаунт\n```\n\n`аккаунт` и аккаунтология.\n")
        self.assert_valid(task)

    def test_localization_placeholder_mismatch_blocks_check(self) -> None:
        task = self.make_task(task_type="localize")
        self.complete_task(task, "# Document {name}\n", "en.md")
        (task / "work/ru.md").write_text("# Документ {name} %(value)s\n", encoding="utf-8")
        write_tsv(
            task / "localization-pairs.tsv",
            ["source_file", "target_file", "source_language", "target_language"],
            [{"source_file": "ru.md", "target_file": "en.md", "source_language": "ru", "target_language": "en"}],
        )
        self.assertIn("placeholder mismatch", self.issues(task))

    def test_localization_inline_code_mismatch_blocks_check(self) -> None:
        task = self.make_task(task_type="localize")
        self.complete_task(task, "# Document `new`\n", "en.md")
        (task / "work/ru.md").write_text("# Документ `old`\n", encoding="utf-8")
        write_tsv(
            task / "localization-pairs.tsv",
            ["source_file", "target_file", "source_language", "target_language"],
            [{"source_file": "ru.md", "target_file": "en.md", "source_language": "ru", "target_language": "en"}],
        )
        self.assertIn("inline code", self.issues(task))

    def test_unknown_source_id_blocks_check(self) -> None:
        task = self.make_task()
        self.complete_task(task)
        write_tsv(
            task / "traceability.tsv",
            ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"],
            [{"requirement_id": "REQ-001", "output_location": "document.md", "source_ids": "SRC-999", "status": "done", "comment": "", "change_type": ""}],
        )
        self.assertIn("unknown source_id", self.issues(task))

    def test_missing_requirement_blocks_check(self) -> None:
        task = self.make_task()
        self.complete_task(task)
        write_tsv(task / "traceability.tsv", ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"], [])
        self.assertIn("missing requirement", self.issues(task))

    def test_blocked_and_conflict_block_finalization(self) -> None:
        for status in ("blocked", "conflict"):
            with self.subTest(status=status):
                task = self.make_task(status)
                self.complete_task(task)
                write_tsv(
                    task / "traceability.tsv",
                    ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"],
                    [{"requirement_id": "REQ-001", "output_location": "document.md", "source_ids": "SRC-001", "status": status, "comment": "Нужны данные", "change_type": ""}],
                )
                results = finalize_task(task, harness_root=self.harness)
                self.assertTrue(any(result.issues for result in results))
                self.assertFalse(any((task / "output").iterdir()))

    def test_not_applicable_requires_comment(self) -> None:
        task = self.make_task()
        self.complete_task(task)
        write_tsv(
            task / "traceability.tsv",
            ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"],
            [{"requirement_id": "REQ-001", "output_location": "", "source_ids": "", "status": "not_applicable", "comment": "", "change_type": ""}],
        )
        self.assertIn("requires comment", self.issues(task))

    def test_successful_finalize_creates_all_results(self) -> None:
        task = self.make_task()
        self.complete_task(task)
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results))
        for name in ("changes.patch", "changes.tsv", "validation.tsv"):
            self.assertTrue((task / name).is_file(), name)
        self.assertEqual("# Готовый документ\n", (task / "output/document.md").read_text(encoding="utf-8"))
        validation = (task / "validation.tsv").read_text(encoding="utf-8")
        self.assertIn("passed", validation)
        self.assertNotIn("failed", validation)

    def test_failed_finalize_preserves_existing_output(self) -> None:
        task = self.make_task()
        self.complete_task(task)
        finalize_task(task, harness_root=self.harness)
        sentinel = task / "output/sentinel.txt"
        sentinel.write_text("keep", encoding="utf-8")
        (task / "work/document.md").write_text("[broken](missing.md)", encoding="utf-8")
        results = finalize_task(task, harness_root=self.harness)
        self.assertTrue(any(result.issues for result in results))
        self.assertEqual("keep", sentinel.read_text(encoding="utf-8"))

    def test_binary_change_is_listed_without_binary_patch(self) -> None:
        task = self.make_task()
        binary = task / "work/image.bin"
        binary.write_bytes(b"\x00\xff\x01")
        self.complete_task(task)
        generate_diff(task)
        changes = (task / "changes.tsv").read_text(encoding="utf-8")
        self.assertIn("binary\timage.bin", changes)
        patch_text = (task / "changes.patch").read_text(encoding="utf-8")
        self.assertNotIn("image.bin", patch_text)
        self.assertIn("document.md", patch_text)

    def test_repeated_checks_are_deterministic(self) -> None:
        task = self.make_task()
        self.complete_task(task, "[broken](missing.md)")
        first = self.issues(task)
        second = self.issues(task)
        self.assertEqual(first, second)

    def test_all_task_types_are_accepted_and_bad_combination_is_rejected(self) -> None:
        for index, task_type in enumerate(sorted(SUPPORTED_TYPES)):
            with self.subTest(task_type=task_type):
                task = self.make_task(f"type-{index}", task_type)
                self.assertTrue((task / "task.toml").is_file())
        task = self.make_task("bad-combination", "api-docs", input_mode="file")
        self.complete_task(task, "# API\n", "api.md")
        self.assertIn("invalid combination", self.issues(task))

    def test_placeholders_block_finalization(self) -> None:
        for index, marker in enumerate(("[PLACEHOLDER: уточнить]", "[Уточнить: уточнить]")):
            with self.subTest(marker=marker):
                task = self.make_task(f"marker-{index}")
                self.complete_task(task, f"# Документ\n\n{marker}\n")
                results = finalize_task(task, harness_root=self.harness)
                self.assertTrue(any(result.issues for result in results))
                self.assertFalse(any((task / "output").iterdir()))

    def test_review_cannot_modify_source_copies(self) -> None:
        task = self.make_task(task_type="review", deliverables=["review.md"], document_type="review")
        self.complete_task(task, "# Отчёт о ревью\n", "review.md")
        self.assert_valid(task)
        (task / "work/original/existing.md").write_text("edited", encoding="utf-8")
        self.assertIn("source copy was modified", self.issues(task))

    def test_source_name_collision_is_rejected(self) -> None:
        other = self.root / "other"
        other.mkdir()
        (other / "existing.md").write_text("other", encoding="utf-8")
        with self.assertRaises(HarnessError):
            new_task("collision", "edit", "goal", "ru", [self.source / "existing.md", other / "existing.md"], harness_root=self.harness)


if __name__ == "__main__":
    unittest.main()
