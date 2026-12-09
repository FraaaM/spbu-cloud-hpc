# Задание 3 - Основы контейнеризации

Система из двух Docker-контейнеров, объединенных в изолированную пользовательскую сеть `bridge`:

- `db` - контейнер базы данных PostgreSQL 16 с автоматической инициализацией схемы и постоянным хранением данных в именованном томе Docker (`postgres_data`);
- `app` - контейнер точки входа (entry point) на базе Python 3.12 (FastAPI, Uvicorn, psycopg), предоставляющий HTTP REST API для чтения и изменения данных в PostgreSQL.

**Образы в Docker Hub:**

- База данных (`db`): https://hub.docker.com/r/maxcherevko/spbu-docker-db
- Точка входа (`app`): https://hub.docker.com/r/maxcherevko/spbu-docker-app

## Архитектура

```text
Client -> HTTP :8000 -> app (spbu-entry-point, FastAPI)
                             |
                             v  [Docker bridge network: app-network]
                        db (spbu-postgres-db, PostgreSQL :5432)
                             |
                             v
                        Docker volume: postgres_data (/var/lib/postgresql/data)
```

Порт PostgreSQL (`5432`) не публикуется на хост-машину. Контейнер базы данных доступен только внутри сети `app-network` по DNS-имени сервиса `db`, поэтому все внешние запросы к данным проходят через контейнер точки входа `app`.

## Структура проекта

- `db/Dockerfile` - сборка образа PostgreSQL 16 (`postgres:16-alpine`) со скриптом начальной инициализации и проверкой состояния (`HEALTHCHECK`);
- `db/init.sql` - создание таблицы `notes` и добавление двух базовых записей при первой инициализации тома;
- `app/Dockerfile` - сборка образа точки входа (`python:3.12-slim`) с разделением слоев зависимостей и кода, запуском от непривилегированного пользователя `appuser` и `HEALTHCHECK`;
- `app/main.py` - реализация HTTP API и взаимодействия с PostgreSQL;
- `app/requirements.txt` - зафиксированные версии Python-зависимостей;
- `app/.dockerignore` - исключение служебных файлов из контекста сборки;
- `docker-compose.yml` - описание обоих сервисов, сети `app-network`, тома `postgres_data` и порядка запуска (`depends_on` с условием `service_healthy`);
- `env.example` - шаблон переменных окружения;
- `tests/test_api.py` - интеграционные тесты HTTP API на стандартной библиотеке Python (`unittest`).

## Конфигурация

Система запускается со значениями параметров по умолчанию из `docker-compose.yml`. При необходимости их можно переопределить через файл `.env`:

```bash
cp env.example .env
```

Основные переменные окружения:

- `POSTGRES_DB` - имя базы данных (по умолчанию `notes_db`);
- `POSTGRES_USER` - пользователь PostgreSQL (по умолчанию `notes_user`);
- `POSTGRES_PASSWORD` - пароль пользователя PostgreSQL (по умолчанию `notes_password`);
- `APP_PORT` - внешний порт точки входа на хосте (по умолчанию `8000`).

## Запуск системы

Все команды выполняются из директории `03-docker-basics`.

Сборка образов локально и запуск обоих контейнеров в фоновом режиме:

```bash
docker compose up -d --build
```

Либо запуск готовых образов из Docker Hub без локальной сборки:

```bash
docker compose pull
docker compose up -d
```

Проверка состояния контейнеров (оба контейнера должны перейти в статус `healthy`):

```bash
docker compose ps
```

Просмотр логов сервисов:

```bash
docker compose logs -f
```

Проверка сети Docker и созданного тома:

```bash
docker network inspect 03-docker-basics_app-network --format '{{range .Containers}}{{.Name}} -> {{.IPv4Address}}{{println}}{{end}}'
docker volume ls --filter name=03-docker-basics
```

## Тестирование

После запуска сервис доступен по адресу `http://localhost:8000`, интерактивная документация OpenAPI (Swagger UI) - по адресу `http://localhost:8000/docs`.

### 1. Проверка доступности сервиса и подключения к БД

```bash
curl -s http://localhost:8000/
curl -s http://localhost:8000/health
```

### 2. Запрос данных из БД через точку входа

Получение списка всех записей (после первого запуска возвращаются 2 начальные записи из `db/init.sql`):

```bash
curl -s http://localhost:8000/notes
```

Добавление новой записи через точку входа:

```bash
curl -s -X POST http://localhost:8000/notes \
  -H "Content-Type: application/json" \
  -d '{"title": "Тестовая запись", "content": "Проверка сохранения данных в PostgreSQL"}'
```

Получение записи по идентификатору и фильтрация по подстроке:

```bash
curl -s http://localhost:8000/notes/3
curl -s "http://localhost:8000/notes?search=PostgreSQL"
```

Обновление и удаление записи:

```bash
curl -s -X PUT http://localhost:8000/notes/3 \
  -H "Content-Type: application/json" \
  -d '{"title": "Обновленная запись", "content": "Измененное содержимое"}'

curl -s -X DELETE http://localhost:8000/notes/3
```

### 3. Проверка сохранности данных при перезапуске контейнеров

Создание записи для проверки персистентности:

```bash
curl -s -X POST http://localhost:8000/notes \
  -H "Content-Type: application/json" \
  -d '{"title": "Проверка персистентности", "content": "Данные должны сохраниться после перезапуска"}'
```

Перезапуск обоих контейнеров:

```bash
docker compose restart
curl -s http://localhost:8000/notes
```

Полная остановка и удаление контейнеров с последующим пересозданием (без удаления тома):

```bash
docker compose down
docker compose up -d
curl -s http://localhost:8000/notes
```

Добавленная запись сохраняется в ответе `GET /notes`, так как каталог данных PostgreSQL хранится в именованном томе `postgres_data`.

При необходимости содержимое таблицы можно также проверить напрямую внутри контейнера БД:

```bash
docker compose exec db psql -U notes_user -d notes_db -c "SELECT id, title, created_at FROM notes ORDER BY id;"
```

### 4. Автоматические интеграционные тесты

```bash
python3 -m unittest discover -s tests -v
```

При изменении внешнего порта можно передать адрес через переменную окружения `BASE_URL`:

```bash
BASE_URL=http://127.0.0.1:8000 python3 -m unittest discover -s tests -v
```

## Остановка и очистка

Остановка и удаление контейнеров с сохранением данных в томе `postgres_data`:

```bash
docker compose down
```

Полная очистка контейнеров, сети и тома с данными БД:

```bash
docker compose down -v
```

## Образы в Docker Hub

Опубликованные образы:

- `maxcherevko/spbu-docker-db:latest` - https://hub.docker.com/r/maxcherevko/spbu-docker-db
- `maxcherevko/spbu-docker-app:latest` - https://hub.docker.com/r/maxcherevko/spbu-docker-app

Команды для повторной сборки и публикации обновленных образов:

```bash
docker login -u maxcherevko
docker compose build
docker compose push
```
