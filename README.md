# spbu-cloud-hpc

Задания по курсу «Облачные и высокопроизводительные вычисления» (СПбГУ).

## Задания

1. [1-cloud-vm](./1-cloud-vm) — развёртывание веб-сервиса на облачной ВМ (Yandex Cloud, IaaS)
2. [3-docker-basics](./3-docker-basics) - основы контейнеризации: сеть из двух Docker-контейнеров (PostgreSQL и HTTP точка входа)
3. [4-kubernetes-basics](./4-kubernetes-basics) - базовые возможности Kubernetes: развертывание реплицируемого backend и внешнего frontend (Deployment, ClusterIP, LoadBalancer)
4. [5-msa-high-level-design](./5-msa-high-level-design) - высокоуровневое проектирование микросервисной архитектуры (MSA High-Level Design): платформа заказа поездок RideFlow (кейс Uber), оценки нагрузки и данных, DDD-декомпозиция и UML-диаграммы
5. [6-rabbitmq-messaging](./6-rabbitmq-messaging) - асинхронное взаимодействие сервисов через RabbitMQ: producer с topic-маршрутизацией, consumer с журналированием результатов и очередью DLQ (Docker Compose и Kubernetes)
6. [7-gitlab-cicd](./7-gitlab-cicd) - автоматизация CI/CD в GitLab: статический анализ, тестирование, multi-stage сборка Docker-образа через DinD и публикация в Docker Hub
