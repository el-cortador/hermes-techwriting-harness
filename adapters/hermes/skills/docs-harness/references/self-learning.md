# Контролируемое самообучение

Используйте встроенный self-improvement loop Hermes, `skill_manage`, persistent memory и Curator. Сторонний marketplace skill для самообучения не требуется.

## Границы

- Learned skills создаются только в `/opt/data/learned-skills`. Базовый skill, ядро, `AGENTS.md`, rules, prompts, tests и Docker-конфигурация не изменяются агентом.
- `skills.write_approval: true` переводит операции `skill_manage` create, edit, patch, delete, write_file и remove_file в staged состояние до решения пользователя. Пользователь просматривает `/skills pending`, `/skills diff <id>` и затем вызывает `/skills approve <id>` или `/skills reject <id>`.
- Gate относится к `skill_manage`, а не к прямым записям через generic file tools, terminal или `execute_code`. Такие обходы запрещены. Read-only mounts защищают baseline и ядро; гарантированный запрет прямых записей в learned volume требует отдельных filesystem permissions.
- `hermes curator lock docs-harness` — policy check, а не sandbox. Read-only mount базового skill образует вторую границу.
- Learned skill не может отменять базовые правила, менять проверки, подделывать `validation.tsv`, разрешать placeholders, игнорировать ненулевой exit code, обходить ревью, называться `docs-harness` или маскировать базовый skill. При конфликте применяются базовые правила, изменение отклоняется.

## Содержимое learned skills

Сохраняйте только обобщённые повторно применимые процедуры после подтверждённого исправления пользователя или успешно проверенного нетривиального процесса. Предпочитайте точечное улучшение существующей процедуры и не создавайте дубликаты.

Не сохраняйте секреты, персональные данные, полные документы, непроверенные факты, временные пути и одноразовые детали задачи в learned skills или memory. Не превращайте каждую правку в новый skill.

Curator consolidation выключен. Включение, массовое adoption, purge и правки baseline выполняет только пользователь после backup. Snapshot `~/.hermes/skills/` не включает отдельный `hermes-learned` volume: для него нужен собственный scoped backup и восстановление без воздействия на чужие ресурсы.

Сторонний skill устанавливается только по явной просьбе пользователя после проверки кода, разрешений и лицензии, с закреплением версии или commit SHA и записью в `THIRD_PARTY_NOTICES.md`. Curated/featured статус не является security audit. Lazy-установка зависимостей выключена; расширения согласуются и добавляются воспроизводимо.
