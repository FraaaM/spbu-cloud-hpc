# Задание 5 - MSA High-Level Design (RideFlow)

Высокоуровневое проектирование микросервисной архитектуры (MSA) для платформы заказа поездок по требованию **RideFlow** (кейс класса Uber).

## 1. Границы системы и требования

### Клиенты и границы (Scope Refinement)

- **Rider Mobile App (iOS / Android)** - просмотр ближайших машин, расчет ETA и тарифа, заказ поездки, отслеживание водителя в реальном времени (WebSocket), оплата, оценки и история.
- **Driver Mobile App (iOS / Android)** - смена статуса Online/Offline, отправка GPS каждые 4 секунды, прием/отклонение офферов, управление этапами поездки, просмотр заработка.
- **Web Ops Portal (Browser)** - проверка документов водителей (KYC), разбор споров и возвратов, мониторинг зон Surge.
- **Вне границ (Out of Scope):** доставка еды, грузоперевозки, совместные поездки (carpooling), VoIP-звонки, собственный движок картографических тайлов (интеграция с внешним Maps API через Anti-Corruption Layer).

### Функциональные требования

- **FR-1:** регистрация, аутентификация (OAuth 2.0 / JWT), управление профилями, автомобилями и KYC-статусом водителей.
- **FR-2:** потоковый прием GPS-координат от водителей (`lat, lng, heading, speed, status, timestamp`) раз в 4 секунды и передача позиции назначенного водителя пассажиру.
- **FR-3:** расчет маршрута, ETA и ориентировочной стоимости поездки с учетом динамического коэффициента спроса и предложения (Surge).
- **FR-4:** подбор ближайших свободных водителей в геозоне и отправка оффера с таймаутом 15 секунд без двойного назначения одного водителя.
- **FR-5:** управление жизненным циклом поездки (`REQUESTED -> MATCHING -> ACCEPTED -> DRIVER_ARRIVED -> IN_PROGRESS -> COMPLETED / CANCELLED`).
- **FR-6:** списание оплаты через внешний PSP (Stripe / Adyen) с гарантией идемпотентности, начисление выплаты водителю (double-entry ledger) и обработка отказов карты.
- **FR-7:** уведомления (Push / SMS / Email), взаимные оценки и просмотр истории поездок.

### Нефункциональные требования (NFR)

- **Доступность:** `99.99%` для основного контура (GPS, матчинг, поездки); `99.9%` для истории, рейтингов и веб-портала.
- **Задержки (p95):** прием GPS `< 50 ms`, расчет тарифа/ETA `< 200 ms`, создание заказа и отправка оффера `< 500 ms`, асинхронное проведение оплаты `< 3 s`.
- **Согласованность (CAP):** строгая (CP / ACID) для статусов поездки, блокировок водителей и платежного ledger; eventual consistency (AP) для координат, Surge-карт, истории и уведомлений.
- **Безопасность:** TLS 1.3 на периметре, JWT Access Token с проверкой на API Gateway, RBAC, mTLS внутри кластера, токенизация карт на стороне PSP (изоляция PCI-DSS).
- **Наблюдаемость (Observability):** эндпоинты `/health/live` и `/health/ready`, метрики Prometheus/Grafana, структурные JSON-логи (Loki/ELK), распределенная трассировка (OpenTelemetry + Jaeger).

## 2. Оценка трафика и данных

Допущения: **100M** зарегистрированных пассажиров и **5M** водителей; **10M DAU** пассажиров, **1M DAU** водителей (**400k** онлайн в среднем, **1M** в пик); **5M поездок/день** (средняя длительность 15 мин = 900 с); GPS-пинг раз в 4 с (~100 Б); пиковый коэффициент **3x** (праздничный потолок **5x**).

### Трафик (RPS / Throughput)

| Поток | Средняя нагрузка | Пиковая нагрузка | Профиль |
|---|---|---|---|
| Запись GPS от водителей (раз в 4 с) | 100 000 RPS | 250 000 RPS | Write-heavy (AP) |
| Создание поездок (`5M / 86 400`) | 58 trips/s | 174 trips/s (5x: ~290) | Transactional (ACID) |
| Одновременно активные поездки | ~52 100 | ~156 250 | Live tracking |
| Live-трекинг пассажирам (WebSocket) | 13 020 msg/s | 39 060 msg/s | Real-time fan-out |
| Запросы оценки тарифа и ETA (4/поездка) | 231 RPS | 694 RPS | Low-latency read |
| Переходы статусов поездки (6/поездка) | 347 RPS | 1 042 RPS | ACID write/read |
| Операции оплаты (2/поездка) | 116 RPS | 347 RPS | Strict ACID |
| Уведомления (5/поездка) | 289 msg/s | 868 msg/s | Async pub/sub |
| Чтение истории и профилей (20M/день) | 231 RPS | 694 RPS | CQRS read |

Пиковая сетевая полоса (без картографических тайлов): ~25 МБ/с (200 Мбит/с) входящего GPS-трафика и ~42.5 МБ/с (340 Мбит/с) исходящего API/WebSocket-трафика (~67.5 МБ/с суммарно).

### Объемы хранения данных

| Хранилище | Расчет | Оперативный / годовой объем | Горизонт 5 лет / TTL |
|---|---|---|---|
| Redis Geo (онлайн-водители) | `1M * 256 B` + индексы + 3x репликация | ~1.5 ГБ RAM | TTL 30 с |
| PostgreSQL (профили и KYC) | `105M * 2 KB` | ~215 ГБ | Медленный рост |
| PostgreSQL (поездки) | `5M/день * 1 KB = 5.12 ГБ/день` | 1.87 ТБ/год | 9.34 ТБ (шардинг) |
| PostgreSQL (платежи и ledger) | `5M/день * 0.5 KB = 2.56 ГБ/день` | 0.93 ТБ/год | 4.67 ТБ |
| ScyllaDB (GPS-треки активных поездок) | `1.125B пингов/день * 64 B = 72 ГБ/день` | 6.48 ТБ (TTL 90 дн.) | Архив S3 Parquet (~5.5 ТБ/год) |
| Apache Kafka (RF=3) | Бизнес-события 7 дн. + GPS 2 ч | ~1.1 ТБ | Ротация по TTL |

Разница в нагрузке между записью GPS (250k RPS, AP) и транзакциями поездок/оплаты (174-1042 RPS, ACID) превышает два порядка, что определяет необходимость разделения на независимые микросервисы и разные СУБД.

## 3. Декомпозиция по DDD (Bounded Contexts)

Домен разбит на 8 ограниченных контекстов по принципу Low Coupling и High Cohesion:

| Bounded Context | Тип (DDD) | Основные агрегаты | Микросервис |
|---|---|---|---|
| Geospatial Tracking | Core | `DriverLocation`, `H3GeoCell`, `RouteTrack` | Location Service |
| Dispatch & Matching | Core | `MatchRequest`, `DriverOffer`, `DriverHoldLock` | Matching Service |
| Trip Management | Core | `Trip`, `TripStateTransition`, `OutboxEvent` | Trip Service |
| Pricing & ETA | Core | `FareQuote`, `SurgeZone`, `PricingRule` | Pricing & Surge Service |
| Payments & Ledger | Supporting | `PaymentTransaction`, `LedgerEntry`, `IdempotencyKey` | Payment Service |
| Ratings & Trip History | Supporting (CQRS) | `TripSummaryView`, `Rating`, `DriverScore` | Review & History Service |
| Identity & Access | Generic | `User`, `AuthSession`, `DriverProfile`, `Vehicle` | User & Identity Service |
| Notifications | Generic | `DeliveryAttempt`, `DeviceToken`, `NotificationTemplate` | Notification Service |

![DDD Bounded Contexts](./diagrams/rendered/01-ddd-bounded-contexts.svg)

Исходники: [PlantUML](./diagrams/src/01-ddd-bounded-contexts.puml), [Mermaid](./diagrams/src/01-ddd-bounded-contexts.mmd).

## 4. High-Level архитектура (C4 Container View)

Внешний HTTP-трафик проходит через CDN/WAF и **API Gateway** (TLS, проверка JWT, Rate Limiting), а постоянные соединения водителей и пассажиров терминируются на выделенном **WebSocket Gateway**. За шлюзом расположены три **BFF** (`Rider BFF`, `Driver BFF`, `Web Ops BFF`), 8 микросервисов с изолированными хранилищами (**Database per Service**), шина событий **Apache Kafka** и контур наблюдаемости (**OpenTelemetry -> Prometheus/Grafana, Loki, Jaeger**).

![High-Level Architecture](./diagrams/rendered/02-high-level-architecture.svg)

Исходники: [PlantUML](./diagrams/src/02-high-level-architecture.puml), [Mermaid](./diagrams/src/02-high-level-architecture.mmd).

## 5. Паттерны MSA и взаимодействие компонентов

В архитектуре применены следующие паттерны:

- **API Gateway (Offloading, Routing) + BFF** - единая точка входа для безопасности/лимитов и отдельные фасады под мобильных и веб-клиентов.
- **Database per Service (Polyglot Persistence)** - у каждого сервиса своя БД без общих таблиц и межсервисных JOIN.
- **Sync gRPC + Async Kafka** - синхронный gRPC используется только там, где нужен мгновенный ответ (`< 200 ms`: расчет тарифа, поиск водителей в H3); передача событий поездки, оплаты и уведомлений идет асинхронно через Kafka (`trip.events` партиционируется по `trip_id`, `driver.location` - по `h3_cell`).
- **Transactional Outbox (Debezium CDC)** - обновление таблицы `trips` и запись события в `outbox_events` выполняются в одной локальной транзакции PostgreSQL (устраняет проблему dual-write).
- **Distributed Lock (`Redis SET lock:driver:{id} trip_id NX EX 15`)** - исключает одновременное назначение одного водителя на две поездки.
- **Payment Saga + Idempotency Key + Компенсация** - при отказе карты физическая поездка не откатывается: в `Trip Service` фиксируется `PAYMENT_DUE` (блокировка новых заказов до обновления карты), а выплата водителю обеспечивается через эскроу.
- **CQRS** - история поездок и рейтинги читаются из денормализованного представления `Review & History Service` (Elasticsearch/MongoDB), не нагружая транзакционную БД поездок.
- **Circuit Breaker + Fallback + DLQ** - при недоступности Maps API расчет переключается на формулу Haversine и среднюю скорость по городу; сбойные уведомления после ретраев попадают в `notifications.dlq`.
- **Server-Side Discovery и оркестрация (Kubernetes)** - внутренний `ClusterIP` DNS, `Single Service per Container`, пробы `/health/live` и `/health/ready`, автоскейлинг HPA и KEDA.

### UML Component Diagram

![UML Component Diagram](./diagrams/rendered/03-uml-component-diagram.svg)

Исходники: [PlantUML](./diagrams/src/03-uml-component-diagram.puml), [Mermaid](./diagrams/src/03-uml-component-diagram.mmd).

### UML Sequence #1 - Заказ поездки и матчинг водителя

![UML Sequence Ride Matching](./diagrams/rendered/04-uml-sequence-ride-matching.svg)

Исходники: [PlantUML](./diagrams/src/04-uml-sequence-ride-matching.puml), [Mermaid](./diagrams/src/04-uml-sequence-ride-matching.mmd).

### UML Sequence #2 - Завершение поездки, Outbox и Payment Saga

![UML Sequence Payment Saga](./diagrams/rendered/05-uml-sequence-payment-saga.svg)

Исходники: [PlantUML](./diagrams/src/05-uml-sequence-payment-saga.puml), [Mermaid](./diagrams/src/05-uml-sequence-payment-saga.mmd).

## 6. Выбор баз данных

| Микросервис | СУБД | CAP | Ключ партиционирования | Назначение |
|---|---|---|---|---|
| User & Identity | PostgreSQL + Redis | CP | `user_id` | Профили, уникальность, RBAC, кэш токенов |
| Location Service | Redis Geo + ScyllaDB + S3 | AP | `h3_cell` / `((trip_id), ts)` | Индекс текущих координат `< 1 ms`, 90-дневные треки и холодный архив Parquet |
| Matching Service | Redis Cluster | CP | `driver_id` | Атомарные TTL-блокировки водителей на 15 с |
| Trip Service | PostgreSQL (шардинг) | CP | `city_id` / `trip_id` | Машина состояний поездки и локальная таблица Outbox |
| Pricing & Surge | Redis + ClickHouse | AP | `h3_cell` / `window_ts` | Коэффициенты Surge (`< 5 ms`) и оконная OLAP-агрегация спроса |
| Payment Service | PostgreSQL | CP | `account_id` / `trip_id` | Double-entry ledger, идемпотентность, финансовый аудит |
| Notification Service | PostgreSQL + Kafka DLQ | AP | `user_id` | Токены устройств, настройки каналов, аудит и DLQ |
| Review & History | Elasticsearch / MongoDB | AP | `rider_id` / `driver_id` | CQRS read-модель для поиска по истории поездок и рейтингов |

## 7. Масштабирование и развертывание (UML Deployment)

- **Active-Active региональные ячейки:** GeoDNS направляет пользователей в ближайший региональный кластер (`eu-central`, `us-east`, `ap-southeast`), локализуя задержки и радиус отказов.
- **Гео-шардирование H3:** разбиение карты на шестиугольные ячейки H3 (равное расстояние до всех 6 соседей) локализует поиск машин и расчет Surge.
- **Автоскейлинг Kubernetes (HPA + KEDA):** `WebSocket Gateway` (20-120 подов) и `Location Service` (15-80 подов) масштабируются по соединениям/CPU/RPS независимо от транзакционных сервисов; `Payment` и `Notification` масштабируются через KEDA по лагу Kafka.
- **Отказоустойчивость данных:** репликация `RF=3` по 3 Availability Zones для Kafka, ScyllaDB и Redis; синхронный standby + Read Replicas + PgBouncer для PostgreSQL.

![UML Deployment & Scalability](./diagrams/rendered/06-uml-deployment-scalability.svg)

Исходники: [PlantUML](./diagrams/src/06-uml-deployment-scalability.puml), [Mermaid](./diagrams/src/06-uml-deployment-scalability.mmd).

## Структура директории

- `README.md` - описание архитектуры, расчетов и принятых решений;
- `diagrams/src/*.puml`, `diagrams/src/*.mmd` - исходники диаграмм в PlantUML и Mermaid;
- `diagrams/rendered/*.svg` - отрисованные векторные диаграммы;
- `presentation/index.html` - презентация проекта (12 слайдов, открывается локально в браузере).
