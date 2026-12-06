#!/usr/bin/env bash
set -euo pipefail

# Установка Cloud VM Demo на Ubuntu 22.04 / 24.04 / 26.04 LTS.
# Запускать с правами root (через sudo).

if [[ "${EUID}" -ne 0 ]]; then
  echo "Ошибка: запустите скрипт через sudo: sudo bash $0" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
INSTALL_DIR="/opt/cloud-demo"
CLOUD_PROVIDER="${CLOUD_PROVIDER:-Yandex Cloud}"

echo "==> [1/6] Установка системных пакетов (python3, nginx, curl)..."
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=120 update -qq
apt-get -o DPkg::Lock::Timeout=120 install -y -qq python3 nginx curl

echo "==> [2/6] Копирование файлов приложения в ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR}"
mkdir -p "${INSTALL_DIR}"
cp -r "${PROJECT_DIR}/app" "${INSTALL_DIR}/app"
chown -R www-data:www-data "${INSTALL_DIR}"
chmod -R u=rwX,g=rX,o=rX "${INSTALL_DIR}"

echo "==> [3/6] Настройка переменных окружения (/etc/default/cloud-demo)..."
cat > /etc/default/cloud-demo <<EOF
APP_HOST=127.0.0.1
APP_PORT=8000
CLOUD_PROVIDER=${CLOUD_PROVIDER}
EOF
chmod 644 /etc/default/cloud-demo

echo "==> [4/6] Настройка systemd-сервиса cloud-demo.service..."
cp "${SCRIPT_DIR}/cloud-demo.service" /etc/systemd/system/cloud-demo.service
chmod 644 /etc/systemd/system/cloud-demo.service
systemctl daemon-reload
systemctl enable cloud-demo.service
systemctl restart cloud-demo.service

echo "==> [5/6] Настройка Nginx (порт 80 -> 127.0.0.1:8000)..."
cp "${SCRIPT_DIR}/nginx.conf" /etc/nginx/sites-available/cloud-demo
chmod 644 /etc/nginx/sites-available/cloud-demo
rm -f /etc/nginx/sites-enabled/default
ln -sf /etc/nginx/sites-available/cloud-demo /etc/nginx/sites-enabled/cloud-demo
nginx -t
systemctl enable nginx
systemctl restart nginx

if command -v ufw >/dev/null 2>&1; then
  if ufw status | grep -qi "Status: active"; then
    echo "==> Открываем порт 80 (HTTP) в UFW..."
    ufw allow 'Nginx HTTP' >/dev/null || ufw allow 80/tcp >/dev/null
  fi
fi

echo "==> [6/6] Проверка работоспособности сервиса..."
ok=0
for _ in 1 2 3 4 5; do
  if curl -fsS http://127.0.0.1/api/health >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 1
done

if [[ "${ok}" -ne 1 ]]; then
  echo "Ошибка: сервис не ответил на http://127.0.0.1/api/health" >&2
  systemctl status cloud-demo.service --no-pager || true
  exit 1
fi

echo ""
echo "Сервис развёрнут и отвечает на порту 80:"
curl -fsS http://127.0.0.1/api/health
echo ""
