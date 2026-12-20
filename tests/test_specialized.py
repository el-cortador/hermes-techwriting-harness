from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doc_harness.checks.api_docs import compare_files, load_openapi, new_operations
from doc_harness.checks.common import format_issues, run_checks
from doc_harness.files import HarnessError, read_tsv, write_tsv
from doc_harness.finalize import finalize_task
from doc_harness.tasks import DEFAULT_FORMAL_OUTPUTS, new_task

TRACE_FIELDS = ["requirement_id", "output_location", "source_ids", "status", "comment", "change_type"]
PAIR_FIELDS = ["source_file", "target_file", "source_language", "target_language"]
FIXTURES = Path(__file__).parent / "fixtures"


class SpecializedScenariosTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.harness = self.root / "harness"
        (self.harness / "rules").mkdir(parents=True)
        shutil.copy2(Path(__file__).parents[1] / "harness.toml", self.harness / "harness.toml")
        shutil.copy2(Path(__file__).parents[1] / "rules" / "document-types.toml", self.harness / "rules" / "document-types.toml")
        (self.harness / "rules" / "terminology.tsv").write_text(
            "language\tpreferred\tforbidden\tcase_sensitive\tscope\n", encoding="utf-8"
        )
        self.counter = 0

    def tearDown(self) -> None:
        self.temp.cleanup()

    def create(self, task_type: str, sources: list[Path], **kwargs) -> Path:
        self.counter += 1
        return new_task(
            f"scenario-{self.counter}",
            task_type,
            "Создать документацию",
            "ru",
            sources,
            harness_root=self.harness,
            **kwargs,
        )

    def trace(self, task: Path, rows: list[dict[str, str]]) -> None:
        write_tsv(task / "traceability.tsv", TRACE_FIELDS, rows)

    def issues(self, task: Path) -> str:
        return format_issues(run_checks(task, self.harness))

    def source_id(self, task: Path, suffix: str) -> str:
        return next(row["source_id"] for row in read_tsv(task / "source-register.tsv") if row["source_path"] == f"source/{suffix}")

    def make_api(self) -> Path:
        return self.create("api-docs", [FIXTURES / "api-docs/documented.yaml", FIXTURES / "api-docs/product.yaml"])

    def complete_api(self, task: Path, extra: str = "") -> None:
        (task / "work/api.md").write_text(
            "# API\n\n## POST /v1/scans\n\nСоздаёт проверку.\n\n### Пример ответа\n\n```json\n{\"scanId\": \"scan-123\"}\n```\n" + extra,
            encoding="utf-8",
        )
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "api.md#post-v1scans", "source_ids": self.source_id(task, "product.yaml"), "status": "done", "comment": "POST /v1/scans", "change_type": ""}])

    def make_release(self) -> Path:
        task = self.create("release-notes", [FIXTURES / "release-notes/jira.json"])
        self.complete_release(task)
        return task

    def complete_release(self, task: Path) -> None:
        (task / "work/release-notes.md").write_text(
            """# Что нового

## Версия продукта

2.0

## Дата выпуска

20 декабря 2026

## Краткое описание

В версии 2.0 добавлена проверка уязвимостей проекта.

## Сводка

- Проверка уязвимостей

## Что нового

### Проверка уязвимостей

Добавлена возможность запускать проверку уязвимостей сохранённого проекта.

**Что изменилось для пользователя:** Пользователь запускает проверку и просматривает её идентификатор.

## Улучшения

Подтверждённые улучшения отсутствуют.

## Изменения в REST API

Изменения REST API отсутствуют.

## Инструкции по обновлению

Обновление до версии 2.0 выполняется по штатной процедуре.

## Обратная связь и поддержка

support@example.com

## Заключение

В версии 2.0 реализована проверка уязвимостей проекта.
""",
            encoding="utf-8",
        )
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "release-notes.md#проверка-уязвимостей", "source_ids": "SRC-001", "status": "done", "comment": "DEMO-101", "change_type": ""}])

    def formal_inputs(self) -> dict[str, str]:
        return {
            "user_guide": "formal-docs/new/user-guide.md",
            "admin_guide": "formal-docs/new/admin-guide.md",
            "previous_specification": "formal-docs/previous/specification.md",
            "previous_test_program": "formal-docs/previous/test-program.md",
            "previous_pilot_plan": "formal-docs/previous/pilot-plan.md",
        }

    def make_formal(self, **kwargs) -> Path:
        task = self.create(
            "formal-docs",
            [FIXTURES / "formal-docs"],
            requirements=["Актуализировать ТЗ", "Актуализировать ПМИ", "Актуализировать план пилота"],
            formal_documents=self.formal_inputs(),
            **kwargs,
        )
        self.complete_formal(task)
        return task

    def complete_formal(self, task: Path) -> None:
        documents = {
            "specification": """# Техническое задание

## Назначение
Система предназначена для проверки проектов.
## Область применения
Проверка сохранённых проектов.
## Требования
REQ-001 Система должна позволять администратору запускать проверку сохранённого проекта.
## Ограничения
Одновременный запуск нескольких проверок одного проекта не поддерживается.
## Критерии приёмки
Система возвращает идентификатор `scanId`.
""",
            "test_program": """# Программа и методика испытаний

## Назначение
Проверка функциональности новой версии.
## Объект и объём испытаний
Проверка сохранённого проекта.
## Состав проверок
TEST-001 Запустить проверку и убедиться, что система возвращает `scanId`.
## Оформление результатов
Результаты регистрируются после проведения испытаний.
""",
            "pilot_plan": """# План пилотного проекта

## Назначение
Проверить применение новой версии.
## Этапы и работы
Выполнить проверку сохранённого проекта.
## Роли
Проверку выполняет администратор.
## Критерии завершения
Получен идентификатор `scanId`.
""",
        }
        guide = self.source_id(task, "formal-docs/new/user-guide.md")
        rows = []
        for index, (role, text) in enumerate(documents.items(), 1):
            value = DEFAULT_FORMAL_OUTPUTS[role]
            path = task / "work" / value
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            rows.append({"requirement_id": f"REQ-{index:03d}", "output_location": value, "source_ids": guide, "status": "done", "comment": "", "change_type": "new"})
        self.trace(task, rows)

    def test_openapi_comparison_uses_exact_method_path_identity(self) -> None:
        documented = load_openapi(FIXTURES / "api-docs/documented.yaml")
        product = load_openapi(FIXTURES / "api-docs/product.yaml")
        rows = new_operations(documented, product)
        self.assertEqual([{"method": "POST", "path": "/v1/scans", "source_locator": "paths./v1/scans.post"}], rows)
        reordered = {"paths": {"/v1/scans": {"post": product["paths"]["/v1/scans"]["post"], "get": {"responses": {}}}}}
        self.assertEqual([], new_operations({"paths": {"/v1/scans": {"post": {}, "get": {}}}}, reordered))

    def test_description_change_and_removed_operation_are_not_new(self) -> None:
        documented = load_openapi(FIXTURES / "api-docs/documented.yaml")
        product = load_openapi(FIXTURES / "api-docs/product.yaml")
        rows = new_operations(documented, product)
        self.assertNotIn(("GET", "/v1/scans"), [(row["method"], row["path"]) for row in rows])
        self.assertNotIn(("DELETE", "/v1/legacy"), [(row["method"], row["path"]) for row in rows])

    def test_new_task_writes_deterministic_api_operation_list(self) -> None:
        task = self.make_api()
        self.assertEqual(
            [{"method": "POST", "path": "/v1/scans", "source_locator": "paths./v1/scans.post"}],
            read_tsv(task / "api-new-endpoints.tsv"),
        )

    def test_api_operation_tsv_missing_duplicate_and_extra_rows_block_check(self) -> None:
        cases = {
            "missing": [],
            "duplicate": [
                {"method": "POST", "path": "/v1/scans", "source_locator": "paths./v1/scans.post"},
                {"method": "POST", "path": "/v1/scans", "source_locator": "paths./v1/scans.post"},
            ],
            "extra": [
                {"method": "POST", "path": "/v1/scans", "source_locator": "paths./v1/scans.post"},
                {"method": "GET", "path": "/v1/scans", "source_locator": "paths./v1/scans.get"},
            ],
        }
        for name, rows in cases.items():
            with self.subTest(name=name):
                task = self.make_api()
                self.complete_api(task)
                write_tsv(task / "api-new-endpoints.tsv", ["method", "path", "source_locator"], rows)
                self.assertIn("operation list differs", self.issues(task))

    def test_api_missing_and_duplicate_headings_block_check(self) -> None:
        for name, text in (("missing", "# API\n"), ("duplicate", "# API\n\n## POST /v1/scans\n\n## POST /v1/scans\n")):
            with self.subTest(name=name):
                task = self.make_api()
                (task / "work/api.md").write_text(text, encoding="utf-8")
                rows = read_tsv(task / "traceability.tsv")
                self.trace(task, [{"requirement_id": "REQ-001", "output_location": "api.md", "source_ids": "SRC-002", "status": "done", "comment": "", "change_type": ""}])
                self.assertIn("exactly once", self.issues(task))

    def test_api_existing_operation_heading_blocks_check(self) -> None:
        task = self.make_api()
        self.complete_api(task, "\n## GET /v1/scans\n")
        self.assertIn("operation is not new", self.issues(task))

    def test_api_no_new_operations_and_empty_paths_are_supported(self) -> None:
        documented = self.root / "documented.yaml"
        product = self.root / "product.yaml"
        documented.write_text("openapi: 3.0.0\npaths: {}\n", encoding="utf-8")
        product.write_text("openapi: 3.0.0\npaths: {}\n", encoding="utf-8")
        task = self.create("api-docs", [documented, product])
        self.assertEqual([], read_tsv(task / "api-new-endpoints.tsv"))
        (task / "work/api.md").write_text("# API\n\nНовые эндпоинты не обнаружены.\n", encoding="utf-8")
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "api.md", "source_ids": "SRC-002", "status": "done", "comment": "Новых операций нет", "change_type": ""}])
        self.assertEqual("", self.issues(task))

    def test_api_invalid_yaml_and_missing_paths_name_file(self) -> None:
        for name, content in (("invalid", "paths: [\n"), ("missing", "openapi: 3.0.0\n")):
            with self.subTest(name=name):
                documented = self.root / f"{name}-documented.yaml"
                product = self.root / f"{name}-product.yaml"
                documented.write_text(content, encoding="utf-8")
                product.write_text("openapi: 3.0.0\npaths: {}\n", encoding="utf-8")
                with self.assertRaises(HarnessError) as raised:
                    self.create("api-docs", [documented, product])
                self.assertIn(documented.name, str(raised.exception))

    def test_api_invalid_json_fence_reports_file_and_line(self) -> None:
        task = self.make_api()
        self.complete_api(task)
        (task / "work/api.md").write_text("# API\n\n## POST /v1/scans\n\n```json\n{broken}\n```\n", encoding="utf-8")
        message = self.issues(task)
        self.assertIn("invalid JSON", message)
        self.assertIn("work/api.md:6", message)

    def test_ui_guide_requires_image_or_figma_source(self) -> None:
        source = self.root / "notes.md"
        source.write_text("# Заметки\n", encoding="utf-8")
        task = self.create("ui-guide", [source])
        (task / "work/ui-guide.md").write_text("# Экран\n\n## Назначение экрана\n## Основные элементы\n## Порядок действий пользователя\n## Проверки и ограничения\n## Результат действия\n", encoding="utf-8")
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "ui-guide.md", "source_ids": "SRC-001", "status": "done", "comment": "", "change_type": ""}])
        self.assertIn("image or figma", self.issues(task))

    def test_figma_json_export_is_recognized(self) -> None:
        source = self.root / "figma.json"
        source.write_text('{"nodes": [{"id": "1:2", "name": "Запустить проверку"}]}', encoding="utf-8")
        task = self.create("ui-guide", [source], input_mode="figma_export")
        self.assertEqual("figma", read_tsv(task / "source-register.tsv")[0]["kind"])

    def test_release_summary_must_match_feature_headings(self) -> None:
        task = self.make_release()
        path = task / "work/release-notes.md"
        path.write_text(path.read_text(encoding="utf-8").replace("- Проверка уязвимостей", "- Другая возможность"), encoding="utf-8")
        self.assertIn("summary items differ", self.issues(task))

    def test_release_feature_requires_user_effect(self) -> None:
        task = self.make_release()
        path = task / "work/release-notes.md"
        path.write_text(path.read_text(encoding="utf-8").replace("**Что изменилось для пользователя:**", "Эффект:"), encoding="utf-8")
        self.assertIn("lacks **Что изменилось для пользователя:**", self.issues(task))

    def test_release_jira_keys_and_changelog_categories_block_check(self) -> None:
        for name, marker in (("jira", "DEMO-101"), ("category", "### Added")):
            with self.subTest(name=name):
                task = self.make_release()
                path = task / "work/release-notes.md"
                path.write_text(path.read_text(encoding="utf-8") + f"\n{marker}\n", encoding="utf-8")
                message = self.issues(task)
                self.assertIn("not allowed", message)

    def test_release_feature_requires_jira_traceability(self) -> None:
        task = self.make_release()
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "release-notes.md#другое", "source_ids": "SRC-001", "status": "done", "comment": "", "change_type": ""}])
        self.assertIn("not linked to a Jira source", self.issues(task))

    def test_formal_missing_any_input_blocks_check(self) -> None:
        for role, relative in self.formal_inputs().items():
            with self.subTest(role=role):
                task = self.make_formal()
                (task / "source" / relative).unlink()
                self.assertIn("missing or empty", self.issues(task))

    def test_formal_missing_any_output_blocks_check(self) -> None:
        for role, relative in DEFAULT_FORMAL_OUTPUTS.items():
            with self.subTest(role=role):
                task = self.make_formal()
                (task / "work" / relative).unlink()
                self.assertIn("missing or empty", self.issues(task))

    def test_formal_output_cannot_overwrite_previous_copy(self) -> None:
        outputs = dict(DEFAULT_FORMAL_OUTPUTS)
        outputs["specification"] = self.formal_inputs()["previous_specification"]
        task = self.make_formal(formal_outputs=outputs)
        self.assertIn("overwrites a previous document", self.issues(task))

    def test_formal_output_requires_traceability(self) -> None:
        task = self.make_formal()
        rows = read_tsv(task / "traceability.tsv")
        rows[0]["output_location"] = "elsewhere.md"
        write_tsv(task / "traceability.tsv", TRACE_FIELDS, rows)
        self.assertIn("has no traceability rows", self.issues(task))

    def test_formal_new_and_changed_require_new_guide_source(self) -> None:
        for change_type in ("new", "changed"):
            with self.subTest(change_type=change_type):
                task = self.make_formal()
                rows = read_tsv(task / "traceability.tsv")
                rows[0]["source_ids"] = self.source_id(task, "formal-docs/previous/specification.md")
                rows[0]["change_type"] = change_type
                write_tsv(task / "traceability.tsv", TRACE_FIELDS, rows)
                self.assertIn("requires a new-version guide", self.issues(task))

    def test_formal_retained_requires_previous_or_task_source(self) -> None:
        task = self.make_formal()
        rows = read_tsv(task / "traceability.tsv")
        rows[0]["change_type"] = "retained"
        write_tsv(task / "traceability.tsv", TRACE_FIELDS, rows)
        self.assertIn("retained content", self.issues(task))

    def test_formal_duplicate_requirement_and_test_ids_block_check(self) -> None:
        for role, identifier in (("specification", "REQ-001"), ("test_program", "TEST-001")):
            with self.subTest(role=role):
                task = self.make_formal()
                path = task / "work" / DEFAULT_FORMAL_OUTPUTS[role]
                path.write_text(path.read_text(encoding="utf-8") + f"\n{identifier} Дублирующийся идентификатор.\n", encoding="utf-8")
                self.assertIn("duplicate requirement or test identifiers", self.issues(task))

    def test_spec2doc_full_cycle_offline(self) -> None:
        task = self.create("spec2doc", [FIXTURES / "spec2doc/requirement.md"])
        (task / "work/document.md").write_text(
            "# Запуск проверки проекта\n\n## Описание\nАдминистратор запускает проверку сохранённого проекта.\n\n## Предварительные условия\nПроект сохранён.\n\n## Порядок выполнения\n1. Запустите проверку проекта.\n\n## Результат выполнения\nСистема показывает `scanId` и статус `RUNNING`.\n\n## Что уточнить\nДополнительные ограничения в постановке не указаны.\n",
            encoding="utf-8",
        )
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "document.md", "source_ids": "SRC-001", "status": "done", "comment": "", "change_type": ""}])
        with patch("urllib.request.urlopen", side_effect=AssertionError("network access")):
            results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results), format_issues(results))
        self.assertTrue((task / "output/document.md").is_file())

    def test_api_docs_full_cycle_offline(self) -> None:
        task = self.make_api()
        self.complete_api(task)
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results), format_issues(results))
        self.assertTrue((task / "output/api.md").is_file())

    def test_ui_guide_full_cycle_offline(self) -> None:
        task = self.create("ui-guide", [FIXTURES / "ui-guide/screen.svg"])
        (task / "work/ui-guide.md").write_text(
            "# Проверка проекта\n\n## Назначение экрана\nЭкран запуска проверки проекта.\n\n## Основные элементы\nНа экране отображаются проект **Hermes** и кнопка **Запустить проверку**.\n\n## Порядок действий пользователя\n1. Нажмите **Запустить проверку**.\n\n## Проверки и ограничения\nДополнительные состояния на скриншоте не представлены.\n\n## Результат действия\nРезультат на скриншоте не показан.\n",
            encoding="utf-8",
        )
        self.trace(task, [{"requirement_id": "REQ-001", "output_location": "ui-guide.md", "source_ids": "SRC-001", "status": "done", "comment": "", "change_type": ""}])
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results), format_issues(results))
        self.assertTrue((task / "output/ui-guide.md").is_file())

    def test_release_notes_full_cycle_offline(self) -> None:
        task = self.make_release()
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results), format_issues(results))
        self.assertTrue((task / "output/release-notes.md").is_file())

    def test_formal_docs_full_cycle_offline(self) -> None:
        task = self.make_formal()
        results = finalize_task(task, harness_root=self.harness)
        self.assertFalse(any(result.issues for result in results), format_issues(results))
        for output in DEFAULT_FORMAL_OUTPUTS.values():
            self.assertTrue((task / "output" / output).is_file())


if __name__ == "__main__":
    unittest.main()
