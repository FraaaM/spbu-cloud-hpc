# Задание 1 — Веб-сервис на облачной ВМ (IaaS)

Веб-приложение для мониторинга виртуальной машины и выполнения серверных вычислений, развёрнутое на ВМ в **Yandex Cloud** (`Ubuntu 26.04 LTS`, `Intel Ice Lake`, `2 vCPU 20%`, `2 ГБ RAM`, `10 ГБ диск`).

**Развёрнутое решение:** http://51.250.90.96

## Архитектура

```text
Browser -> HTTP :80 -> Nginx (reverse proxy) -> Python HTTP API (:8000, systemd)
```

- `app/server.py` — многопоточный HTTP-сервер на стандартной библиотеке Python 3 (без внешних зависимостей):
  - `GET /` — веб-интерфейс с живыми метриками ВМ, запуском вычислений и сравнением моделей `IaaS / PaaS / SaaS / FaaS / On-Premises`;
  - `GET /api/health` — проверка состояния сервиса;
  - `GET /api/info` — системная телеметрия ВМ (vCPU, Load Average, RAM, диск, ОС, аптайм, счётчик запросов);
  - `GET` / `POST /api/compute` — поиск простых чисел до `limit` (`10..1 000 000`) решетом Эратосфена на CPU ВМ с замером времени выполнения.
- `deploy/nginx.conf` — конфигурация Nginx на 80-м порту.
- `deploy/cloud-demo.service` — `systemd`-сервис с автозапуском.
- `deploy/install.sh` — скрипт установки на Ubuntu.
- `deploy/deploy.ps1` — деплой на ВМ с Windows через `tar` + `scp` + `ssh`.
- `tests/test_server.py` — модульные и HTTP-тесты.

## Локальный запуск

```powershell
# Тесты
python -m unittest discover -s tests -v

# Запуск сервера
python app/server.py --host 127.0.0.1 --port 8000
```

После запуска сервис доступен на `http://127.0.0.1:8000`.

## Деплой на ВМ

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\deploy.ps1 -ServerIP "<PUBLIC_IP>" -User "yc-user"
```
