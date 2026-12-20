---
name: docs-harness
description: Создание, обновление, ревью и локализация документации, а также spec2doc, api-docs, ui-guide, release-notes и formal-docs через CLI docs-harness.
---

# Docs Harness

Перед задачей прочитайте `/opt/docs-harness/AGENTS.md`, `/opt/docs-harness/harness.toml`, workflow из `default_workflow`, применимые правила и промпт. Определите тип задачи и остановитесь с конкретными вопросами при отсутствии критических входных данных.

1. Создавайте задачу через `/opt/docs-harness-venv/bin/python -m doc_harness new` из `/opt/docs-harness`. Источники принимайте только из `/workspace/inbox` или явно разрешённого пользователем read-only пути.
2. Работайте только с `/opt/docs-harness/tasks/<task-id>/work/`. Не изменяйте `source/`, `inbox/`, ядро, правила, тесты, общие и базовый skills.
3. Заполните реестры и матрицу трассируемости. Используйте локальные снимки без обращений к внешним API; web search как источник продуктовых фактов требует отдельного разрешения и регистрации снимка.
4. Запустите `check`, покажите конкретные ошибки и устраните их до финализации. Не заменяйте детерминированные проверки самоотчётом.
5. Формируйте `diff` и `finalize` только штатным CLI. Не объявляйте результат готовым при `blocked`, `conflict`, placeholders или ненулевом коде проверки.
6. Верните пути к `output/`, host-путь `tasks/<task-id>/output/`, фактический статус проверок и открытые вопросы.

Не устанавливайте пакеты, skills и расширения самостоятельно. Не изменяйте baseline и не создавайте learned skill с именем `docs-harness`. Правила контролируемого самообучения находятся в `references/self-learning.md`.
