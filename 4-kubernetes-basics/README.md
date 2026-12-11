# Задание 4 - Базовые возможности Kubernetes

Развертывание распределенного backend-frontend приложения в кластере Kubernetes с разделением внешнего и внутреннего сетевого контура, репликацией и автоматическим восстановлением подов:

- `backend` - внутренний HTTP-сервис на базе Python 3.12 (FastAPI, Uvicorn), прослушивающий внутренний порт `8000`, реплицированный на 3 пода через `Deployment` и доступный только внутри кластера через сервис `ClusterIP`;
- `frontend` - внешний HTTP-сервис на базе Python 3.12 (FastAPI, Uvicorn), прослушивающий порт `8080`, перенаправляющий входящие запросы на `backend-service:8000` и опубликованный вне кластера через сервис `LoadBalancer` с назначенным внешним IP-адресом.

## Архитектура

```text
External Client -> HTTP :8080 -> frontend-service (Service, LoadBalancer, EXTERNAL-IP)
                                        |
                                        v
                                 frontend-deployment (2 replicas, port 8080)
                                        |
                                        v  [Cluster DNS: http://backend-service:8000]
                                 backend-service (Service, ClusterIP, port 8000)
                                        |
                                        v
                                 backend-deployment (3 replicas, port 8000)
```

Сервис `backend-service` имеет тип `ClusterIP` и не публикуется за пределы кластера. Взаимодействие с ним выполняется по внутреннему DNS-имени `backend-service` на порту `8000`, при этом `kube-proxy` балансирует подключения между всеми активными репликами `backend-deployment`. В каждом ответе `backend` возвращает имя пода (`pod_name`), его IP-адрес (`pod_ip`), имя узла (`node_name`) и локальный счетчик обработанных запросов (`request_count`), что позволяет напрямую отслеживать распределение трафика между репликами.

## Структура проекта

- `backend/main.py` - реализация внутреннего HTTP-сервиса (`GET /health`, `GET /`, `GET /api/info`, `POST /api/echo`);
- `backend/Dockerfile` - сборка образа `spbu-k8s-backend:1.0` на базе `python:3.12-slim` с запуском от непривилегированного пользователя (UID `1000`) и `HEALTHCHECK`;
- `backend/requirements.txt` - зафиксированные зависимости backend-сервиса;
- `backend/.dockerignore` - исключение служебных файлов из контекста сборки;
- `frontend/main.py` - реализация внешнего прокси-сервиса (`GET /health`, `GET /status`, `GET /`, `POST /echo`), перенаправляющего запросы на `BACKEND_URL`;
- `frontend/Dockerfile` - сборка образа `spbu-k8s-frontend:1.0` на базе `python:3.12-slim` с запуском от непривилегированного пользователя (UID `1000`) и `HEALTHCHECK`;
- `frontend/requirements.txt` - зафиксированные зависимости frontend-сервиса;
- `frontend/.dockerignore` - исключение служебных файлов из контекста сборки;
- `k8s/backend-deployment.yaml` - манифест `Deployment` для `backend` (`replicas: 3`, `readinessProbe`, `livenessProbe`, лимиты ресурсов, Downward API для `POD_NAME`, `POD_IP`, `NODE_NAME`);
- `k8s/backend-service.yaml` - манифест `Service` типа `ClusterIP` для внутреннего доступа к `backend` на порту `8000`;
- `k8s/frontend-deployment.yaml` - манифест `Deployment` для `frontend` (`replicas: 2`, переменная `BACKEND_URL=http://backend-service:8000`, проверки работоспособности, лимиты ресурсов);
- `k8s/frontend-service.yaml` - манифест `Service` типа `LoadBalancer` для публикации `frontend` вовне на порту `8080`;
- `tests/test_k8s_app.py` - интеграционные тесты (доступность, проксирование `GET`/`POST`, валидация, проверка балансировки по репликам `backend`) на базе стандартной библиотеки Python (`unittest`).

## Требования

Для локального запуска необходимы:

- Docker;
- `kubectl`;
- локальный кластер Kubernetes (`k3d` на базе `k3s` или `Minikube`).

Все команды ниже выполняются из директории `4-kubernetes-basics`.

## Сборка образов и запуск кластера

Сборка Docker-образов приложений:

```bash
docker build -t spbu-k8s-backend:1.0 ./backend
docker build -t spbu-k8s-frontend:1.0 ./frontend
```

### Вариант 1 - запуск через k3d (легковесный кластер на базе Docker)

Создание кластера с пробросом порта `8080` на встроенный балансировщик нагрузки и импорт локальных образов:

```bash
k3d cluster create spbu-k8s --port "8080:8080@loadbalancer" --wait
k3d image import spbu-k8s-backend:1.0 spbu-k8s-frontend:1.0 -c spbu-k8s
```

### Вариант 2 - запуск через Minikube

Запуск кластера Minikube с драйвером Docker и загрузка локальных образов в узел кластера:

```bash
minikube start --driver=docker
minikube image load spbu-k8s-backend:1.0
minikube image load spbu-k8s-frontend:1.0
```

Для назначения `EXTERNAL-IP` сервису типа `LoadBalancer` в Minikube необходимо запустить в отдельном терминале:

```bash
minikube tunnel
```

## Развертывание в Kubernetes

Применение манифестов `Deployment` и `Service`:

```bash
kubectl apply -f k8s/backend-deployment.yaml
kubectl apply -f k8s/backend-service.yaml
kubectl apply -f k8s/frontend-deployment.yaml
kubectl apply -f k8s/frontend-service.yaml
```

Ожидание завершения развертывания обоих `Deployment`:

```bash
kubectl rollout status deployment/backend-deployment
kubectl rollout status deployment/frontend-deployment
```

Проверка состояния `Deployment`, `Service`, `Pod` и `EndpointSlice`:

```bash
kubectl get deployments,services,pods -o wide
kubectl get endpointslices -l kubernetes.io/service-name=backend-service
```

После развертывания:

- `backend-deployment` имеет статус `3/3` (`READY`);
- `frontend-deployment` имеет статус `2/2` (`READY`);
- `backend-service` имеет тип `ClusterIP` и `EXTERNAL-IP: <none>`;
- `frontend-service` имеет тип `LoadBalancer` и назначенный `EXTERNAL-IP`.

## Тестирование

### 1. Определение внешнего IP-адреса и проверка базовых эндпоинтов

Получение внешнего IP-адреса `frontend-service`:

```bash
EXTERNAL_IP=$(kubectl get svc frontend-service -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
echo "Frontend external URL: http://${EXTERNAL_IP}:8080"
```

Проверка состояния `frontend`, связности с `backend` и основного маршрута:

```bash
curl -s "http://${EXTERNAL_IP}:8080/health"
curl -s "http://${EXTERNAL_IP}:8080/status"
curl -s "http://${EXTERNAL_IP}:8080/"
```

При использовании `k3d` с параметром `--port "8080:8080@loadbalancer"` сервис также доступен по адресу `http://127.0.0.1:8080` (документация OpenAPI - `http://127.0.0.1:8080/docs`).

### 2. Проверка перенаправления POST-запроса на backend

```bash
curl -s -X POST "http://${EXTERNAL_IP}:8080/echo" \
  -H "Content-Type: application/json" \
  -d '{"message": "Kubernetes test request", "sender": "external-client"}'
```

В ответе возвращаются метаданные пода `frontend` и ответ от конкретной реплики `backend` с переданным сообщением.

### 3. Проверка репликации и балансировки нагрузки

Выполнение серии запросов для проверки распределения обращений между репликами `backend-deployment`:

```bash
for i in $(seq 1 12); do
  curl -s "http://${EXTERNAL_IP}:8080/" | python3 -c "import sys, json; d = json.load(sys.stdin); print(f'frontend={d[\"frontend\"][\"pod_name\"]} -> backend={d[\"backend\"][\"pod_name\"]} (count={d[\"backend\"][\"request_count\"]})')"
done
```

В выводе отображаются разные имена подов `backend-deployment-*`, что подтверждает балансировку трафика через `backend-service`.

### 4. Проверка изоляции внутреннего сервиса backend

Получение внутреннего адреса `backend-service` и проверка его недоступности за пределами кластера:

```bash
BACKEND_CLUSTER_IP=$(kubectl get svc backend-service -o jsonpath='{.spec.clusterIP}')
curl -sS --max-time 3 "http://${BACKEND_CLUSTER_IP}:8000/health"
```

Запрос с хост-машины завершается по таймауту или ошибкой соединения, так как `ClusterIP` маршрутизируется только внутри кластера.

### 5. Проверка самовосстановления (Self-healing) и масштабирования

Удаление одного пода `backend` и наблюдение за автоматическим созданием замены контроллером `Deployment`:

```bash
POD_TO_DELETE=$(kubectl get pods -l app=backend -o jsonpath='{.items[0].metadata.name}')
kubectl delete pod "${POD_TO_DELETE}"
kubectl get pods -l app=backend -w
```

Ручное масштабирование числа реплик `backend`:

```bash
kubectl scale deployment/backend-deployment --replicas=4
kubectl rollout status deployment/backend-deployment
kubectl get pods -l app=backend

kubectl scale deployment/backend-deployment --replicas=3
kubectl rollout status deployment/backend-deployment
```

### 6. Автоматические интеграционные тесты

Запуск тестов по внешнему IP-адресу `frontend-service`:

```bash
BASE_URL="http://${EXTERNAL_IP}:8080" MIN_BACKEND_REPLICAS=3 python3 -m unittest discover -s tests -v
```

Либо через локальный порт проброшенного балансировщика (`http://127.0.0.1:8080`):

```bash
BASE_URL="http://127.0.0.1:8080" MIN_BACKEND_REPLICAS=3 python3 -m unittest discover -s tests -v
```

Просмотр логов подов при диагностике:

```bash
kubectl logs -l app=frontend --tail=50
kubectl logs -l app=backend --tail=50
```

## Остановка и очистка

Удаление ресурсов приложения из кластера:

```bash
kubectl delete -f k8s/frontend-service.yaml
kubectl delete -f k8s/frontend-deployment.yaml
kubectl delete -f k8s/backend-service.yaml
kubectl delete -f k8s/backend-deployment.yaml
```

Остановка или удаление локального кластера:

```bash
# Для k3d
k3d cluster delete spbu-k8s

# Для Minikube
minikube stop
minikube delete
```
