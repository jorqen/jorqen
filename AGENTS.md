# jorqen

Публичный репозиторий статического сайта-резюме (`https://jorqen.link`) и генератора PDF/DOCX/TXT.
Язык коммитов и документации кода — русский.

## Источники данных и публичность
- Публичный источник текста резюме — [resume/resume.yaml](resume/resume.yaml) (схема [resume/resume.schema.yaml](resume/resume.schema.yaml)).
- Описания GitHub-проектов берутся из карточек репозиториев в снимок `resume/github_projects.json` (`make sync-github`); сборка `make build` читает только локальный снимок и не ходит в сеть.
- В публичный git и на GitHub Pages попадают только код сборки, публичные медиа и данные `resume.yaml`. Внутренние рабочие заметки, факты с подоплёкой, переписка и личные контакты сверх `resume.yaml` в репозиторий не коммитить.
- На рабочей машине владельца локальный внутренний контекст лежит вне git в каталоге `~/.local/share/jorqen-resume` — читать его оттуда перед правкой контента или подачи. Личная накладка `resume/resume.local.yaml` остаётся в `.gitignore`.
- Не читай `.venv/**`.

## Проверка и публикация
- Гейт перед любым коммитом: `make build && make test && ~/.nvm/versions/node/v22.18.0/bin/pyright` (нужен `pdftotext`/`pdfinfo` из poppler). Красный гейт — коммитить нечего.
- Workflow Pages: [build-resumes.yml](.github/workflows/build-resumes.yml), только `workflow_dispatch`. После push в `master` запускать `gh workflow run build-resumes.yml --ref master`, дождаться успеха и проверить живой прод `https://jorqen.link/ru/` и `/en/` (PDF — ровно 2 страницы, кликабельные ссылки).
