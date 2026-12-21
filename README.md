# docs-harness

Переносимый харнесс для изолированной подготовки технической документации coding-агентами. Ядро копирует локальные источники в задачу, проверяет рабочие результаты и публикует их только после успешной валидации.

Ядро не запускает модель и не является agent runtime. Оно работает без Docker и Hermes. Отдельный адаптер `adapters/hermes/` запускает Hermes Agent с Webapp в выделенном Compose-проекте.

## Требования и установка

Для ядра требуется Python 3.11 или новее. Из корня репозитория:

```bash
python -m venv .venv
python -m pip install -e .
```

Единственная сторонняя runtime-зависимость ядра — PyYAML. Для Hermes-адаптера дополнительно требуются Docker Engine и Docker Compose v2.

## Быстрый старт

Создайте задачу из одного или нескольких локальных источников:

```bash
python -m doc_harness new \
  --id demo-edit \
  --type edit \
  --goal "Обновить описание" \
  --language ru \
  --source /absolute/path/to/docs \
  --deliverable document.md \
  --requirement "Обновить подтвержденные сведения"
```

Агент редактирует только `tasks/demo-edit/work/`, заполняет `traceability.tsv` и применимые реестры. Исходные копии в `source/` изменять нельзя.

```bash
python -m doc_harness check tasks/demo-edit
python -m doc_harness diff tasks/demo-edit
python -m doc_harness finalize tasks/demo-edit
```

Результат публикуется в `tasks/demo-edit/output/`. Финализация также обновляет `changes.patch`, `changes.tsv`, `validation.tsv` и `report.md`.

`check` возвращает `0` при успехе, `1` при нарушениях и `2` при некорректном вызове или невозможности выполнить операцию. `finalize` повторно запускает проверки и не публикует результат при `blocked`, `conflict`, placeholders или любом ненулевом результате проверки.

Скрытые файлы копируются, пустые каталоги сохраняются. Каталоги `.git` и `output` внутри источников исключаются согласно `harness.toml`; симлинки отклоняются. DOCX, PDF и изображения регистрируются и копируются без извлечения текста.

## Типы задач

- `create` — создание документации;
- `edit` — обновление документации;
- `review` — отдельный отчет о ревью;
- `localize` — локализация RU/EN;
- `specification` — ТЗ и спецификации;
- `spec2doc` — черновик пользовательской инструкции из постановки;
- `api-docs` — документация новых операций по двум OpenAPI YAML;
- `ui-guide` — руководство по скриншотам или локальному экспорту Figma;
- `release-notes` — release notes по локальной пачке Jira-тикетов;
- `formal-docs` — ТЗ, ПМИ и план пилотного проекта по новым руководствам и предыдущим формальным документам.

Общие правила находятся в `AGENTS.md`, `rules/` и `prompts/`. Файл `workflows/default.toml` связывает типы задач с промптами и описывает жизненный цикл `new → work → check → diff → finalize`.

### `spec2doc`

```bash
python -m doc_harness new \
  --id demo-spec2doc --type spec2doc \
  --goal "Подготовить пользовательскую инструкцию" \
  --language ru --source tests/fixtures/spec2doc/requirement.md
```

В рабочем документе отделите цель и роль пользователя от реализации. Неподтвержденные технические сведения оформляйте как вопросы или placeholders в черновике; перед финализацией их необходимо разрешить.

### `api-docs`

Передайте документированный и продуктовый OpenAPI YAML:

```bash
python -m doc_harness new \
  --id demo-api --type api-docs \
  --goal "Описать новые операции API" --language ru \
  --source tests/fixtures/api-docs/documented.yaml \
  --source tests/fixtures/api-docs/product.yaml \
  --api-documented documented.yaml --api-product product.yaml
```

Эквивалентная секция `tasks/demo-api/task.toml`:

```toml
[api_comparison]
documented_file = "documented.yaml"
product_file = "product.yaml"
```

Команда `new` детерминированно создает `api-new-endpoints.tsv` с полями `method`, `path`, `source_locator`. Идентичность операции — точная пара HTTP-метода и пути. Изменение описания или удаление операции не создает новую строку. Документируйте только перечисленные новые операции по продуктовому YAML, используя документированный YAML как образец стиля. Пустой список новых операций и пустой `paths` допустимы: не выдумывайте документацию в этом случае.

### `ui-guide`

```bash
python -m doc_harness new \
  --id demo-ui --type ui-guide \
  --goal "Описать экран" --language ru \
  --source tests/fixtures/ui-guide/screen.svg
```

Допустимы изображения и локальный JSON-экспорт Figma. Описывайте только видимые элементы, читаемые подписи и подтвержденные переходы. Не восстанавливайте скрытую бизнес-логику по расположению элементов; ограничения входных данных фиксируйте в отчете и матрице.

### `release-notes`

```bash
python -m doc_harness new \
  --id demo-release --type release-notes \
  --goal "Подготовить release notes" --language ru \
  --source tests/fixtures/release-notes/jira.json
```

Вход — локальный JSON-массив или каталог таких снимков. Для тикета используются доступные поля `key`, `type`, `status`, `summary`, `description`, `fixVersion`, `components`, сведения об иерархии и сопутствующие метаданные. Пример обобщенного элемента:

```json
{
  "key": "DEMO-101",
  "type": "Story",
  "status": "Done",
  "summary": "Новая возможность",
  "description": "Подтвержденное описание возможности",
  "fixVersion": "1.0",
  "components": ["Example"]
}
```

Каждая пользовательская возможность связывается с Jira-источником в `traceability.tsv`. Заголовки возможностей должны совпадать со `## Сводка`, а описание каждой возможности должно содержать `**Что изменилось для пользователя:**`. Прямые обращения к Jira, changelog и отдельный release-mapping не используются.

### `formal-docs`

```bash
python -m doc_harness new \
  --id demo-formal --type formal-docs \
  --goal "Актуализировать комплект формальных документов" --language ru \
  --source tests/fixtures/formal-docs
```

По умолчанию `task.toml` содержит пять ролевых входов и три выхода:

```toml
[formal_documents]
user_guide = "new/user-guide.md"
admin_guide = "new/admin-guide.md"
previous_specification = "previous/specification.md"
previous_test_program = "previous/test-program.md"
previous_pilot_plan = "previous/pilot-plan.md"

[formal_outputs]
specification = "formal/specification.md"
test_program = "formal/test-program.md"
pilot_plan = "formal/pilot-plan.md"
```

Новые руководства подтверждают продуктовые факты. Предыдущие формальные документы задают структуру и стиль и подтверждают сохранение сведения только при явном статусе `retained`. Выходные файлы размещаются отдельно в `work/formal/` и не перезаписывают копии предыдущих документов.

### Локализация

Для `localize` заполните `localization-pairs.tsv`:

```text
source_file	target_file	source_language	target_language
ru.md	en.md	ru	en
```

Пути указываются относительно `work/`. Проверяются placeholders, inline code и соответствие пар. Сетевая проверка ссылок не выполняется.

## Форматы задачи

`task.toml` содержит тип, язык, цель, режим входа и выхода, deliverables и требования. Поля `allow_network = false` и `allow_original_writes = false` являются базовым контрактом. Дополнительные секции `api_comparison`, `formal_documents` и `formal_outputs` показаны выше.

TSV-файлы используют UTF-8 и строку заголовков:

- `source-register.tsv`: `source_id`, `original_path`, `source_path`, `sha256`, `kind`, `locator`;
- `traceability.tsv`: `requirement_id`, `output_location`, `source_ids`, `status`, `comment`, `change_type`;
- `localization-pairs.tsv`: исходный и целевой файлы и языки;
- `api-new-endpoints.tsv`: детерминированный список новых API-операций;
- `validation.tsv`: результаты автоматических проверок;
- `changes.tsv`: перечень изменений между `source/` и `work/`.

Несколько `source_ids` разделяются `;`. Статус `not_applicable` требует комментария. Для `done` нужны выходное расположение и зарегистрированные источники. Не редактируйте отчеты ради обхода ошибки: исправляйте рабочий документ, матрицу или входные данные.

## Общие и локальные артефакты

В репозиторий можно коммитить только обезличенные правила и структуру харнесса:

- `AGENTS.md`, `harness.toml`, `rules/`, `prompts/` и `templates/`;
- `workflows/default.toml` и `skills/docs-harness/SKILL.md`;
- синтетические `tests/fixtures/`.

Проектные правила размещайте в игнорируемом `local/workflow.toml` и других файлах внутри `local/`. Рабочие задачи `tasks/`, входные файлы `adapters/hermes/inbox/`, состояние `data/`, `.env`, секреты и локальная конфигурация Hermes исключены из Git. Реальные документы, проектные идентификаторы, контакты, внутренние URL и их пересказы не переносите в общие артефакты.

## Подключение внешнего coding-агента

Добавьте в проектные инструкции агента следующий фрагмент и адаптируйте только выбор локальных источников:

```text
Перед документационной задачей прочитайте AGENTS.md, harness.toml,
workflows/default.toml, применимые rules/ и prompts/.
Создайте задачу через python -m doc_harness new.
Редактируйте только tasks/<task-id>/work/ и заполните traceability.tsv.
Запустите check, устраните конкретные ошибки, затем выполните diff и finalize.
Не изменяйте источники и не финализируйте результат при ошибках или placeholders.
```

Переносимый вариант также находится в `skills/docs-harness/SKILL.md`. Для проектных дополнений используйте `local/`, не раскрывая их в общем skill.

## Hermes Webapp в Docker

Адаптер использует официальный образ Hermes, отдельное окружение `/opt/docs-harness-venv` и официальный entrypoint. Compose создает собственные container, data volume, learned volume и bridge network. Состояние других экземпляров Hermes не монтируется.

### Подготовка и запуск

Все команды ниже выполняются из `adapters/hermes/`.

1. Создайте локальный `.env` и зафиксируйте стабильную версию или digest базового образа:

   ```bash
   cp .env.example .env
   ```

   В `.env.example` закреплен `nousresearch/hermes-agent:v1.0.7`. При смене `HERMES_WEBAPP_PORT` также измените `webapp.public_url` ниже. Имена ресурсов должны оставаться уникальными для этого экземпляра.

2. Выполните read-only preflight перед первым запуском и после смены имен ресурсов или порта:

   ```bash
   python preflight.py
   ```

   При коллизии имени, чужом volume, занятом порте или недоступном Docker preflight завершается ошибкой и ничего не создает.

3. Соберите только образ адаптера:

   ```bash
   docker compose build hermes
   ```

4. До запуска gateway настройте модель через штатный мастер. Это интерактивная команда; provider credentials сохраняются только в собственном `/opt/data/.env`:

   ```bash
   docker compose run --rm --no-deps hermes setup
   ```

5. При остановленном gateway примените конфигурацию адаптера штатными командами:

   ```bash
   docker compose run --rm --no-deps hermes config set webapp.enabled true
   docker compose run --rm --no-deps hermes config set webapp.host 0.0.0.0
   docker compose run --rm --no-deps hermes config set webapp.port 9120
   docker compose run --rm --no-deps hermes config set webapp.public_url http://localhost:9120
   docker compose run --rm --no-deps hermes config set skills.write_approval true
   docker compose run --rm --no-deps hermes config set skills.create_dir /opt/data/learned-skills
   docker compose run --rm --no-deps hermes config set memory.write_approval true
   docker compose run --rm --no-deps hermes config set curator.enabled true
   docker compose run --rm --no-deps hermes config set curator.consolidate false
   docker compose run --rm --no-deps hermes config set curator.prune_builtins false
   docker compose run --rm --no-deps hermes config set curator.backup.enabled true
   docker compose run --rm --no-deps hermes config set curator.backup.keep 5
   docker compose run --rm --no-deps hermes config set security.allow_lazy_installs false
   ```

   Для нестандартного host-порта `9120` внутри контейнера сохраняется, а `webapp.public_url` должен содержать выбранный `HERMES_WEBAPP_PORT`.

6. Настройте sign-in provider. Для изолированного localhost-сценария допустим локальный пароль:

   ```bash
   docker compose run --rm --no-deps hermes webapp password --username docs-admin
   ```

   Команда запрашивает пароль без вывода на экран и сохраняет только scrypt-хеш. Для автоматизации используйте `--password-stdin` с неотслеживаемым защищенным файлом; пароль не передавайте аргументом командной строки. Вместо локального пароля можно настроить Nous Portal OAuth штатным `hermes webapp register`. Флаги обхода аутентификации не используются.

7. Запустите gateway и заблокируйте базовый skill:

   ```bash
   docker compose up -d
   docker compose exec hermes hermes curator lock docs-harness
   docker compose exec hermes hermes webapp --status
   ```

8. Откройте `http://localhost:<HERMES_WEBAPP_PORT>` и войдите выбранным способом. Поместите входные файлы в `adapters/hermes/inbox/`, затем вызовите `/docs-harness` в Webapp.

Пример запроса агенту:

```text
/docs-harness Создай задачу типа edit из /workspace/inbox/example.md.
Цель — обновить документ на русском языке. Заполни traceability.tsv,
выполни check, diff и finalize. Верни путь к output и фактический статус проверок.
```

Внутри контейнера CLI вызывается из `/opt/docs-harness`:

```bash
/opt/docs-harness-venv/bin/python -m doc_harness --help
```

### Монтирования и границы записи

- корень репозитория `/opt/docs-harness` — read-only;
- `/opt/docs-harness/tasks` — отдельный read-write mount для задач и результатов;
- `/workspace/inbox` — read-only входные файлы;
- `/opt/data/skills/docs-harness` — read-only базовый skill;
- `/opt/data` — собственное постоянное состояние Hermes;
- `/opt/data/learned-skills` — отдельный learned volume.

Настройки, setup и смена пароля выполняются через `docker compose run` только при остановленном gateway. Для работающего экземпляра используйте `docker compose exec`: два процесса не должны одновременно открывать один Hermes data directory или `state.db`.

Не публикуются порты OpenAI-compatible API `8642` и deprecated dashboard `9119`. Docker socket, host network, privileged mode и общие external volumes/networks не используются.

### Controlled self-learning

`skills.write_approval: true` переводит операции `skill_manage` create, edit, patch, delete, write_file и remove_file в staged состояние. Просматривайте предложения встроенного self-improvement loop:

```text
/skills pending
/skills diff <id>
/skills approve <id>
/skills reject <id>
```

Сохраняйте только обобщенные повторно применимые процедуры после подтвержденного исправления или успешно проверенного нетривиального процесса. Не сохраняйте секреты, персональные данные, полные документы, временные пути и одноразовые детали задачи.

Gate относится к `skill_manage`, а не к прямым записям через generic file tools, terminal или `execute_code`. Такие обходы запрещены инструкциями. Гарантированный запрет прямых записей в learned volume между ревью требует отдельных filesystem permissions.

`hermes curator lock docs-harness` — policy check, а не sandbox; read-only mount обеспечивает вторую границу. Learned skill не может называться `docs-harness`, маскировать baseline, ослаблять правила, менять проверки, подделывать `validation.tsv`, разрешать placeholders или обходить ревью. При конфликте применяются базовые правила, изменение отклоняется.

Curator consolidation по умолчанию выключен. Включение, массовое adoption, purge, правки baseline и установка сторонних skills выполняются только пользователем после проверки и backup. Автоматическая lazy-установка зависимостей выключена.

### Backup и rollback

Перед mutating review создайте штатный snapshot Curator:

```bash
docker compose exec hermes hermes curator backup --reason "before review"
docker compose exec hermes hermes curator rollback --list
```

Rollback выполняйте после просмотра списка через `hermes curator rollback --id <backup-id>`. Snapshot дерева skills не включает отдельный `hermes-learned` volume.

Для отдельных архивов остановите gateway и создайте игнорируемый каталог. Архив `/opt/data` содержит credentials и состояние, поэтому храните его как секрет:

```bash
docker compose stop
mkdir -p ../../data/backups
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps --entrypoint /bin/sh hermes \
  -c 'tar -C /opt/data -cf - .' > ../../data/backups/hermes-data.tar
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps --entrypoint /bin/sh hermes \
  -c 'tar -C /opt/data/learned-skills -cf - .' > ../../data/backups/hermes-learned.tar
```

Для безопасного rollback learned volume задайте в `.env` новое имя, например `HERMES_LEARNED_VOLUME=hermes-docs-harness-learned-restored`, выполните `python preflight.py` и распакуйте архив уже в новый пустой volume:

```bash
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps --entrypoint /bin/sh hermes \
  -c 'tar -C /opt/data/learned-skills -xf -' < ../../data/backups/hermes-learned.tar
```

Проверьте восстановленные skills и только затем используйте новое имя постоянно. Прежний volume и архив сохраняются для обратного переключения. Удаление любых данных выполняется отдельно, после проверки архива и с явно указанным именем ресурса этого проекта.

### Остановка, обновление и завершение

```bash
docker compose stop
docker compose start
docker compose down
```

`down` не удаляет named volumes. Для обновления закрепите новую версию или digest `HERMES_IMAGE`, затем выполните scoped сборку и пересоздание:

```bash
python preflight.py
docker compose build hermes
docker compose up -d --no-deps hermes
```

Не используйте массовую очистку или остановку Docker-ресурсов, удаление volumes при обычном `down` или прямые команды над generic контейнером `hermes`. Backup, перенос и удаление данных — отдельные операции только с точными именами ресурсов этого проекта.

## Тесты

Обычный offline-набор не требует Docker, Hermes, inference credentials и сети:

```bash
python -m unittest discover -s tests -v
```

Docker smoke запускается только с явным opt-in:

```bash
HERMES_DOCKER_SMOKE=1 python -m unittest tests/test_hermes_docker.py -v
```

Smoke-тест использует уникальный test-run ID, синтетические документы и отдельный sentinel-контейнер. Он проверяет сборку, официальный entrypoint, CLI, полный документационный цикл, read-only mounts, Webapp sign-in и неизменность sentinel. Через штатные `skill_manage` и обработчики `/skills` отдельно проверяются staged diff, reject без записи, approve, запрет замены baseline и сохранность approved skill после `down/up`. Удаляются только ресурсы с именами этого test-run ID. В обычном наборе эти тесты явно отображаются как skipped.

Полный сценарий с настроенной моделью запускается отдельно после завершения установки основного экземпляра:

```bash
HERMES_UI_SMOKE=1 python -m unittest tests/test_hermes_ui.py -v
```

Тест останавливает только gateway выбранного Compose-проекта, задает новый случайный пароль `docs-admin` через stdin и снова запускает gateway. Затем он проходит реальный вход, получает одноразовый WebSocket ticket, создает Webapp-сессию через `/api/ws` JSON-RPC и вызывает `/docs-harness` с синтетическим Markdown-источником. Проверяются полный цикл до `finalize`, точное содержимое результата, повторный host `check` и неизменность источника. Тестовые сессия, задача и inbox-файл удаляются; provider config, named volumes и остальные задачи сохраняются, gateway остается запущенным. Для следующего интерактивного входа задайте пароль заново штатной командой из раздела установки.

По умолчанию используются `hermes-docs-harness` и порт `9120`; при других именах передайте те же `COMPOSE_PROJECT_NAME`, `HERMES_CONTAINER_NAME`, `HERMES_DATA_VOLUME`, `HERMES_LEARNED_VOLUME`, `HERMES_NETWORK_NAME` и `HERMES_WEBAPP_PORT`, что использует основной экземпляр. Тест требует работающий provider и может выполняться дольше из-за ответов модели и повторных ходов после ошибок tool use. Отсутствие явного opt-in отображается как skipped и не считается пройденной UI-приемкой.

## Ограничения

Ограничения путей защищают файловые операции харнесса, но не заменяют изоляцию всего coding-агента на уровне ОС или контейнера. Hermes-адаптер добавляет контейнерную и read-only изоляцию, но не делает произвольный код агента безопасным по определению.

Автоматические проверки контролируют структуру, целостность и связи, но не доказывают техническую истинность текста, полноту описания схем или качество перевода. Эти свойства проверяют агент и человек по локальным источникам.
