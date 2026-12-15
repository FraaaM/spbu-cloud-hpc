# Задание 7 - GitLab CI/CD

REST API сервис управления задачами (`Task Tracker CI/CD API`) на базе Python 3.12 (FastAPI, Pydantic, Uvicorn) с настроенным конвейером непрерывной интеграции и доставки (CI/CD) в GitLab:

- CI-контур - автоматический статический анализ кода (`ruff`, `mypy`, `bandit`), модульное и интеграционное тестирование (`pytest`) с контролем покрытия и публикацией отчетов JUnit/Cobertura;
- CD-контур - многоступенчатая сборка Docker-образа через Docker-in-Docker (`docker:27-dind`), smoke-проверка запущенного контейнера и автоматическая публикация версионированного образа в Docker Hub (`maxcherevko/spbu-cicd-tasks`).

**Ресурсы и результаты:**

- GitLab репозиторий: https://gitlab.com/FraaaM/spbu-cloud-hpc
- Результат работы CI/CD пайплайна (passed, 4 стадии, покрытие 96.05%): https://gitlab.com/FraaaM/spbu-cloud-hpc/-/pipelines/3204273291
- Список пайплайнов проекта: https://gitlab.com/FraaaM/spbu-cloud-hpc/-/pipelines
- Docker Registry (Docker Hub): https://hub.docker.com/r/maxcherevko/spbu-cicd-tasks
- Конфигурация пайплайна: [7-gitlab-cicd/.gitlab-ci.yml](./.gitlab-ci.yml) (подключается из корневого [`.gitlab-ci.yml`](../.gitlab-ci.yml) через `include:local`)

## Архитектура CI/CD пайплайна

```text
Push / Merge Request / Tag
   |
   v
+-----------------------------------------------------------------------+
|  Stage 1: lint (CI, параллельное выполнение, pip cache)               |
|    - lint:ruff    -> проверка стиля (PEP 8) и форматирования          |
|    - lint:mypy    -> строгая статическая проверка типов               |
|    - lint:bandit  -> статический анализ безопасности кода             |
+-----------------------------------------------------------------------+
   |
   v
+-----------------------------------------------------------------------+
|  Stage 2: test (CI)                                                   |
|    - test:pytest  -> модульные и API-тесты, контроль coverage >= 85%  |
|                      артефакты: reports/junit.xml, reports/coverage.xml
+-----------------------------------------------------------------------+
   |
   v
+-----------------------------------------------------------------------+
|  Stage 3: build (CD, Docker-in-Docker: docker:27-dind)                |
|    - docker:build-verify -> сборка multi-stage образа с build-args    |
|                             и smoke-тест /health и /version           |
+-----------------------------------------------------------------------+
   |  (ветка main или Git-тег)
   v
+-----------------------------------------------------------------------+
|  Stage 4: publish (CD, Docker-in-Docker: docker:27-dind)              |
|    - docker:publish -> docker login (Masked/Protected переменные),    |
|                        сборка с --cache-from и публикация в Docker Hub|
|                        тегов :<commit-sha>, :latest и :<git-tag>      |
+-----------------------------------------------------------------------+
```

### Особенности реализации пайплайна

1. Предотвращение дублирующих запусков (`workflow:rules`) - при наличии открытого Merge Request запускается только MR-пайплайн; на основной ветке и тегах выполняются все 4 стадии.
2. Ускорение обратной связи - задачи этапа `lint` выполняются параллельно, зависимости Python кэшируются в `.cache/pip`, а на этапе `publish` используется кэш слоев Docker (`--cache-from`).
3. Изолированная сборка образов (DinD) - задачи `docker:build-verify` и `docker:publish` используют клиент `docker:27-cli` и сервисный контейнер `docker:27-dind` с TLS (`/certs`).
4. Проверка артефакта до публикации - стадия `build` запускает собранный контейнер и проверяет ответы `/health` и `/version` (включая соответствие `git_commit_sha` текущему коммиту).
5. Воспроизводимость и стратегия отката - каждый образ публикуется с неизменяемым тегом `${CI_COMMIT_SHORT_SHA}` (а также `latest` для основной ветки и `${CI_COMMIT_TAG}` для релизных тегов), что позволяет откатиться на конкретный коммит без пересборки.
6. Безопасная работа с секретами - учетные данные Docker Hub передаются только через переменные GitLab CI/CD (`DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`), авторизация выполняется через `--password-stdin`, а `after_script` завершает сессию через `docker logout`.

## Приложение Task Tracker API

Сервис реализует REST API управления задачами со встроенной валидацией переходов жизненного цикла (`todo -> in_progress -> done` / `cancelled`), нормализацией тегов, фильтрацией и расчетом агрегированных метрик:

| Метод и путь | Назначение |
| :--- | :--- |
| `GET /` | Метаданные сервиса, версия сборки и список доступных эндпоинтов |
| `GET /health` | Проверка работоспособности контейнера (`HEALTHCHECK`) и число задач |
| `GET /version` | Версия релиза, `git_commit_sha` и `build_date`, переданные на этапе сборки Docker |
| `GET /tasks` | Список задач с фильтрацией по `status`, `priority`, `tag`, `assignee`, `search` |
| `POST /tasks` | Создание задачи (валидация полей, дедупликация и нормализация тегов) |
| `GET /tasks/stats` | Статистика по статусам, приоритетам и процент выполнения активных задач |
| `GET /tasks/{task_id}` | Получение задачи по идентификатору |
| `PATCH /tasks/{task_id}` | Частичное обновление и контроль допустимости перехода статуса (`409 Conflict` при нарушении) |
| `DELETE /tasks/{task_id}` | Удаление задачи |

## Структура проекта

- `.gitlab-ci.yml` - описание стадий `lint`, `test`, `build`, `publish`, шаблонов задач, правил запуска и артефактов;
- `Dockerfile` - multi-stage сборка образа на базе `python:3.12-slim` (изолированное виртуальное окружение в стадии `builder`, непривилегированный пользователь `appuser` с UID `1000`, `HEALTHCHECK`, метаданные OCI и build-аргументы `APP_VERSION`, `GIT_COMMIT_SHA`, `BUILD_DATE`);
- `.dockerignore` - исключение служебных каталогов, тестов и конфигураций из контекста сборки Docker;
- `docker-compose.yml` - конфигурация локального запуска сервиса на порту `8090`;
- `pyproject.toml` - единые настройки инструментов статического анализа (`ruff`, `mypy`, `bandit`) и тестирования (`pytest`, `coverage`);
- `requirements.txt` - зафиксированные runtime-зависимости (`fastapi`, `uvicorn`, `pydantic`);
- `requirements-dev.txt` - зависимости для CI-проверок и тестов (`pytest`, `pytest-cov`, `httpx`, `ruff`, `mypy`, `bandit`);
- `app/models.py` - Pydantic-схемы запросов и ответов, перечисления `TaskStatus`/`TaskPriority` и таблица допустимых переходов `ALLOWED_TRANSITIONS`;
- `app/service.py` - бизнес-логика управления задачами, потокобезопасное хранилище, фильтрация и расчет статистики;
- `app/main.py` - FastAPI-приложение и обработчики HTTP-маршрутов;
- `tests/test_service.py` - модульные тесты бизнес-логики, валидации и переходов статусов;
- `tests/test_api.py` - интеграционные тесты HTTP API через `FastAPI TestClient`;
- `runner/docker-compose.runner.yml` - конфигурация запуска собственного локального GitLab Runner в Docker (с поддержкой DinD);
- `runner/register-runner.sh` - скрипт регистрации локального GitLab Runner в проекте GitLab.com.

## Настройка и запуск в GitLab.com

### 1. Подготовка репозитория и переменных CI/CD

Репозиторий настраивается в GitLab.com двумя равнозначными способами:

- публикация полного репозитория `spbu-cloud-hpc` (корневой `.gitlab-ci.yml` автоматически подключает `7-gitlab-cicd/.gitlab-ci.yml`);
- публикация каталога `7-gitlab-cicd` как отдельного проекта (пайплайн автоматически определяет контекст сборки).

В проекте GitLab необходимо задать переменные окружения (`Settings -> CI/CD -> Variables`):

| Ключ | Значение | Флаги |
| :--- | :--- | :--- |
| `DOCKERHUB_USERNAME` | `maxcherevko` | Protected |
| `DOCKERHUB_TOKEN` | Personal Access Token из Docker Hub (права Read & Write) | Protected, Masked |

### 2. Использование локального GitLab Runner (Docker / WSL)

Если на аккаунте GitLab.com недоступны общие раннеры (Instance runners), можно подключить собственный раннер на базе Docker Executor с флагом `--docker-privileged` для работы `docker:27-dind`:

1. В GitLab открыть `Settings -> CI/CD -> Runners -> New project runner`, отметить `Run untagged jobs`, создать раннер и скопировать токен аутентификации (`glrt-...`).
2. Из директории `7-gitlab-cicd` запустить контейнер раннера и выполнить регистрацию:

```bash
docker compose -f runner/docker-compose.runner.yml up -d
GITLAB_RUNNER_TOKEN="glrt-..." sh runner/register-runner.sh
```

3. Выполнить `git push` в ветку `main` (либо нажать `Build -> Pipelines -> Run pipeline` в интерфейсе GitLab) и дождаться успешного прохождения всех 4 стадий (`lint -> test -> build -> publish`).

Остановка локального раннера после завершения работы:

```bash
docker compose -f runner/docker-compose.runner.yml down
```

## Локальная проверка CI и CD

Все команды выполняются из директории `7-gitlab-cicd`.

### 1. Запуск статического анализа и тестов в контейнере Python 3.12

Проверка выполняется в том же образе `python:3.12-slim`, что и в GitLab CI:

```bash
docker run --rm -v "$(pwd):/workspace" -w /workspace python:3.12-slim sh -c "
  pip install --no-cache-dir -r requirements-dev.txt &&
  ruff check app tests &&
  ruff format --check app tests &&
  mypy app tests &&
  bandit -r app -c pyproject.toml &&
  pytest --cov=app --cov-report=term-missing --cov-fail-under=85
"
```

### 2. Локальная сборка и запуск Docker-образа

Сборка образа и запуск контейнера через Docker Compose (внешний порт `8090` по умолчанию):

```bash
docker compose up -d --build
docker compose ps
```

Либо запуск готового образа, опубликованного CD-пайплайном в Docker Hub:

```bash
docker pull maxcherevko/spbu-cicd-tasks:latest
docker run -d --name spbu-cicd-tasks -p 8090:8000 maxcherevko/spbu-cicd-tasks:latest
```

### 3. Ручное тестирование HTTP API

Проверка состояния и метаданных сборки:

```bash
curl -s http://localhost:8090/health
curl -s http://localhost:8090/version
```

Создание, перевод по жизненному циклу и просмотр статистики задач:

```bash
curl -s -X POST http://localhost:8090/tasks \
  -H "Content-Type: application/json" \
  -d '{"title": "Проверить CI/CD пайплайн", "priority": "high", "tags": ["ci", "gitlab"]}'

curl -s -X PATCH http://localhost:8090/tasks/1 \
  -H "Content-Type: application/json" \
  -d '{"status": "in_progress"}'

curl -s -X PATCH http://localhost:8090/tasks/1 \
  -H "Content-Type: application/json" \
  -d '{"status": "done"}'

curl -s http://localhost:8090/tasks/stats
```

Остановка и удаление локального контейнера:

```bash
docker compose down
```
