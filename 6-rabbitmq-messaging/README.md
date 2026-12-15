# Задание 6 - Приложение с RabbitMQ

Асинхронная распределенная система генерации и обработки расчетных задач на базе брокера сообщений RabbitMQ (протокол AMQP 0-9-1), поддерживающая развертывание через Docker Compose и Kubernetes:

- `rabbitmq` - брокер сообщений RabbitMQ 3.13 с включенным плагином Management UI / HTTP API и постоянным хранением данных (`rabbitmq_data`);
- `producer` - сервис на базе Python 3.12 (`pika`), периодически генерирующий задачи для расчетов и публикующий их в `topic`-обменник `calc.tasks` с подтверждением доставки (`publisher confirms`) и флагом персистентности сообщений (`delivery_mode=2`);
- `consumer` - сервис-обработчик на базе Python 3.12 (`pika`), развернутый в виде двух специализированных ролей (`consumer-math` и `consumer-stats`), выполняющий арифметические и статистические операции, записывающий результаты в стандартный вывод и структурированный JSONL-журнал (`/var/log/consumer/results.log`), а при ошибке валидации или вычисления отклоняющий сообщение (`basic_nack(..., requeue=False)`) в очередь недоставленных сообщений `calc.dlq`.

## Архитектура и маршрутизация AMQP

```text
producer (периодическая генерация задач, publisher confirms, delivery_mode=2)
   |
   |  routing_key: calc.math.{add|sub|mul|div|sqrt}
   |               calc.stats.{mean|median|variance}
   v
[Exchange: calc.tasks (type: topic, durable)]
   |
   +--- binding: calc.math.*  ---> [Queue: calc.math.queue (durable, DLX -> calc.dlx)]
   |                                  |
   |                                  v
   |                               consumer-math (auto_ack=False, QoS prefetch=10)
   |                                  |
   |                                  +--- успех   -> запись в журнал + basic_ack
   |                                  +--- ошибка  -> запись в журнал + basic_nack(requeue=False)
   |
   +--- binding: calc.stats.* ---> [Queue: calc.stats.queue (durable, DLX -> calc.dlx)]
                                      |
                                      v
                                   consumer-stats (auto_ack=False, QoS prefetch=10)
                                      |
                                      +--- успех   -> запись в журнал + basic_ack
                                      +--- ошибка  -> запись в журнал + basic_nack(requeue=False)

Отклоненные сообщения (basic_nack, requeue=False):
calc.math.queue / calc.stats.queue -> [Exchange: calc.dlx (type: direct, durable)]
                                         |
                                         +--- binding: calc.dlq -> [Queue: calc.dlq (durable, max-length=1000)]
```

### Гарантии доставки и обработка ошибок

Для обеспечения надежной доставки по модели `at-least-once` используются:

- устойчивые (`durable`) обменники и очереди;
- персистентные сообщения (`delivery_mode=2`) и подтверждение публикации (`confirm_delivery`);
- ручное подтверждение обработки (`auto_ack=False`, `basic_ack`) и ограничение буфера выборки (`basic_qos(prefetch_count=10)`);
- контур Dead Letter Exchange (`calc.dlx`) -> Dead Letter Queue (`calc.dlq`) с ограничением длины очереди (`x-max-length: 1000`, `x-overflow: drop-head`) и сохранением заголовка `x-death`.

Поддерживаемые операции и сценарии отказа (перенаправления в `calc.dlq`):

| Маршрут (`routing_key`) | Очередь | Операции | Примеры причин отклонения в DLQ |
| :--- | :--- | :--- | :--- |
| `calc.math.*` | `calc.math.queue` | `add`, `sub`, `mul`, `div`, `sqrt` | деление на ноль (`b=0`), корень из отрицательного числа (`x<0`), неизвестная операция, некорректный JSON |
| `calc.stats.*` | `calc.stats.queue` | `mean`, `median`, `variance` | пустой массив `values`, менее 2 элементов для `variance`, нечисловые элементы, несоответствие маршруту |

В режиме периодической работы `producer` с заданной долей (`FAILURE_RATE`, по умолчанию `0.25`) специально формирует некорректные задачи, чтобы работу маршрутизации в `calc.dlq` можно было наблюдать сразу после запуска системы.

## Структура проекта

- `producer/main.py` - периодический генератор расчетных задач с поддержкой одноразовой отправки из CLI (`--once`) и проверкой состояния;
- `producer/Dockerfile` - сборка образа `spbu-rmq-producer:1.0` на базе `python:3.12-slim` с непривилегированным пользователем (UID `1000`) и `HEALTHCHECK`;
- `producer/requirements.txt` - зависимости сервиса `producer` (`pika==1.3.2`);
- `producer/.dockerignore` - исключение служебных файлов из контекста сборки;
- `consumer/calculator.py` - модуль валидации JSON-сообщений и вычисления арифметических и статистических операций;
- `consumer/main.py` - обработчик очередей RabbitMQ с записью результатов в журнал, ручным `basic_ack` и отклонением ошибочных сообщений в DLQ через `basic_nack(..., requeue=False)`;
- `consumer/Dockerfile` - сборка образа `spbu-rmq-consumer:1.0` на базе `python:3.12-slim` с непривилегированным пользователем (UID `1000`) и `HEALTHCHECK`;
- `consumer/requirements.txt` - зависимости сервиса `consumer` (`pika==1.3.2`);
- `consumer/.dockerignore` - исключение служебных файлов из контекста сборки;
- `docker-compose.yml` - конфигурация развертывания RabbitMQ, `producer`, `consumer-math` и `consumer-stats` в Docker Compose;
- `env.example` - шаблон переменных окружения для Docker Compose;
- `k8s/00-namespace.yaml` - пространство имен `rabbitmq-app`;
- `k8s/01-configmap.yaml` - `ConfigMap` с параметрами топологии и сервисов;
- `k8s/02-secret.yaml` - `Secret` с учетными данными RabbitMQ;
- `k8s/03-rabbitmq-deployment.yaml` - `PersistentVolumeClaim` и `Deployment` для брокера RabbitMQ с пробами `readinessProbe` и `livenessProbe`;
- `k8s/04-rabbitmq-service.yaml` - внутренний `Service` (`ClusterIP`) на портах `5672` (AMQP) и `15672` (Management API/UI);
- `k8s/05-producer-deployment.yaml` - `Deployment` для сервиса `producer`;
- `k8s/06-consumer-math-deployment.yaml` - `Deployment` для `consumer-math` (2 реплики для параллельной обработки `calc.math.queue`);
- `k8s/07-consumer-stats-deployment.yaml` - `Deployment` для `consumer-stats` (обработка `calc.stats.queue`);
- `tests/test_calculator.py` - модульные тесты расчетных операций и валидации сообщений;
- `tests/test_rabbitmq_app.py` - интеграционные тесты топологии, маршрутизации, обработки, DLQ и периодической генерации через RabbitMQ Management HTTP API (на базе стандартной библиотеки Python `unittest`).

## Конфигурация

Система работает с параметрами по умолчанию из `docker-compose.yml` и `k8s/01-configmap.yaml`. При запуске через Docker Compose параметры можно переопределить в файле `.env`:

```bash
cp env.example .env
```

Основные переменные окружения:

- `RABBITMQ_USER` - пользователь RabbitMQ (по умолчанию `rmq_user`);
- `RABBITMQ_PASSWORD` - пароль пользователя RabbitMQ (по умолчанию `rmq_password`);
- `RABBITMQ_VHOST` - виртуальный хост RabbitMQ (по умолчанию `/`);
- `RABBITMQ_AMQP_PORT` - внешний порт AMQP на хосте (по умолчанию `5672`);
- `RABBITMQ_MGMT_PORT` - внешний порт RabbitMQ Management UI/API на хосте (по умолчанию `15672`);
- `PRODUCE_INTERVAL_SEC` - интервал периодической отправки задач в секундах (по умолчанию `2.0`);
- `FAILURE_RATE` - доля преднамеренно некорректных задач от `0.0` до `1.0` для проверки DLQ (по умолчанию `0.25`);
- `PREFETCH_COUNT` - число неподтвержденных сообщений на одного потребителя (по умолчанию `10`);
- `DLQ_MAX_LENGTH` - максимальное число сообщений в очереди `calc.dlq` (по умолчанию `1000`).

---

## Вариант 1 - Развертывание с помощью Docker Compose

Все команды выполняются из директории `6-rabbitmq-messaging`.

### Запуск системы

Сборка локальных образов и запуск всех сервисов в фоновом режиме:

```bash
docker compose up -d --build
```

Проверка состояния контейнеров (все контейнеры должны перейти в статус `healthy`):

```bash
docker compose ps
```

Просмотр журналов работы сервисов в реальном времени:

```bash
docker compose logs -f producer consumer-math consumer-stats
```

Веб-интерфейс RabbitMQ Management UI доступен по адресу `http://localhost:15672` (логин `rmq_user`, пароль `rmq_password`).

### Ручное тестирование в Docker Compose

1. Проверка очередей, подключенных потребителей и числа сообщений (включая `calc.dlq`):

```bash
docker compose exec rabbitmq rabbitmqctl list_queues name durable consumers messages messages_ready messages_unacknowledged
```

2. Проверка привязок (bindings) и маршрутизации:

```bash
docker compose exec rabbitmq rabbitmqctl list_bindings source_name destination_name routing_key
```

3. Отправка тестовой корректной задачи через CLI `producer`:

```bash
docker compose exec producer python main.py --once \
  --routing-key calc.math.div \
  --operation div \
  --params '{"a": 84, "b": 4}' \
  --task-id manual-ok-01
```

4. Отправка тестовой ошибочной задачи (деление на ноль -> отклонение в `calc.dlq`):

```bash
docker compose exec producer python main.py --once \
  --routing-key calc.math.div \
  --operation div \
  --params '{"a": 10, "b": 0}' \
  --task-id manual-fail-01
```

5. Отправка поврежденного JSON-сообщения (ошибка декодирования -> отклонение в `calc.dlq`):

```bash
docker compose exec producer python main.py --once \
  --routing-key calc.stats.mean \
  --raw-body '{invalid-json' \
  --task-id manual-badjson-01
```

6. Просмотр записей в файле журнала результатов обработки (`consumer_logs`):

```bash
docker compose exec consumer-math tail -n 20 /var/log/consumer/results.log
```

7. Просмотр отклоненных сообщений в очереди `calc.dlq` без их удаления (с заголовком `x-death`):

```bash
curl -s -u rmq_user:rmq_password -X POST http://127.0.0.1:15672/api/queues/%2F/calc.dlq/get \
  -H "Content-Type: application/json" \
  -d '{"count": 5, "ackmode": "ack_requeue_true", "encoding": "auto"}'
```

8. Проверка сохранности очередей и сообщений в `calc.dlq` при перезапуске брокера:

```bash
docker compose restart rabbitmq
docker compose exec rabbitmq rabbitmqctl list_queues name messages
```

### Остановка и очистка (Docker Compose)

Остановка и удаление контейнеров с сохранением томов `rabbitmq_data` и `consumer_logs`:

```bash
docker compose down
```

Полная очистка контейнеров, сети и томов:

```bash
docker compose down -v
```

---

## Вариант 2 - Развертывание с помощью Kubernetes

Для развертывания требуются Docker, `kubectl` и локальный кластер Kubernetes (`k3d` или `Minikube`). Если ранее запускался стек через Docker Compose, остановите его (`docker compose down`), чтобы освободить порт `15672` для `port-forward`.

### Сборка и загрузка образов в кластер

Сборка Docker-образов из директории `6-rabbitmq-messaging` (флаг `--provenance=false` отключает генерацию OCI attestation-манифестов для совместимости с `k3d image import` в Docker BuildKit):

```bash
docker build --provenance=false -t spbu-rmq-producer:1.0 ./producer
docker build --provenance=false -t spbu-rmq-consumer:1.0 ./consumer
```

Загрузка образов в кластер (выберите используемый инструмент):

```bash
# Для k3d (при отсутствии кластера предварительно: k3d cluster create spbu-k8s --wait)
k3d image import spbu-rmq-producer:1.0 spbu-rmq-consumer:1.0 -c spbu-k8s

# Для Minikube (при отсутствии кластера предварительно: minikube start --driver=docker)
minikube image load spbu-rmq-producer:1.0
minikube image load spbu-rmq-consumer:1.0
```

### Применение манифестов и проверка состояния

Создание пространства имен и развертывание всех компонентов:

```bash
kubectl apply -f k8s/
```

Ожидание готовности всех `Deployment`:

```bash
kubectl -n rabbitmq-app rollout status deployment/rabbitmq-deployment
kubectl -n rabbitmq-app rollout status deployment/producer-deployment
kubectl -n rabbitmq-app rollout status deployment/consumer-math-deployment
kubectl -n rabbitmq-app rollout status deployment/consumer-stats-deployment
```

Проверка состояния подов, сервисов и PVC:

```bash
kubectl -n rabbitmq-app get deployments,services,pods,pvc -o wide
```

Просмотр журналов `producer` и `consumer`:

```bash
kubectl -n rabbitmq-app logs -l app=producer --tail=20
kubectl -n rabbitmq-app logs -l role=consumer-math --tail=20
kubectl -n rabbitmq-app logs -l role=consumer-stats --tail=20
```

Просмотр файла журнала результатов внутри пода `consumer`:

```bash
MATH_POD=$(kubectl -n rabbitmq-app get pods -l role=consumer-math -o jsonpath='{.items[0].metadata.name}')
kubectl -n rabbitmq-app exec "${MATH_POD}" -- tail -n 15 /var/log/consumer/results.log
```

Проверка очередей непосредственно в поде RabbitMQ:

```bash
RMQ_POD=$(kubectl -n rabbitmq-app get pods -l app=rabbitmq -o jsonpath='{.items[0].metadata.name}')
kubectl -n rabbitmq-app exec "${RMQ_POD}" -- rabbitmqctl list_queues name durable consumers messages
```

Доступ к RabbitMQ Management UI и HTTP API с хост-машины через проброс порта:

```bash
kubectl -n rabbitmq-app port-forward svc/rabbitmq-service 15672:15672
```

После запуска `port-forward` интерфейс доступен по адресу `http://127.0.0.1:15672`, а интеграционные тесты запускаются стандартной командой без изменения адреса.

Масштабирование числа потребителей очереди `calc.stats.queue`:

```bash
kubectl -n rabbitmq-app scale deployment/consumer-stats-deployment --replicas=2
kubectl -n rabbitmq-app rollout status deployment/consumer-stats-deployment
kubectl -n rabbitmq-app get pods -l app=consumer
```

### Удаление ресурсов из Kubernetes

```bash
kubectl delete -f k8s/
```

---

## Автоматическое тестирование

Все тесты написаны на стандартной библиотеке Python (`unittest`) и не требуют установки дополнительных пакетов на хосте.

1. Запуск модульных тестов расчетного модуля и валидации (не требует запущенного RabbitMQ):

```bash
python3 -m unittest tests/test_calculator.py -v
```

2. Запуск интеграционных тестов против запущенного стека (Docker Compose или Kubernetes с активным `port-forward` на порт `15672`):

```bash
python3 -m unittest tests/test_rabbitmq_app.py -v
```

3. Запуск полного набора тестов:

```bash
python3 -m unittest discover -s tests -v
```

При нестандартных параметрах подключения адрес и учетные данные передаются через переменные окружения:

```bash
RABBITMQ_API_URL="http://127.0.0.1:15672/api" RABBITMQ_USER="rmq_user" RABBITMQ_PASSWORD="rmq_password" \
  python3 -m unittest discover -s tests -v
```
