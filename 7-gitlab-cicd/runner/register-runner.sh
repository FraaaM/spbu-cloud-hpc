#!/usr/bin/env sh
set -eu

GITLAB_URL="${GITLAB_URL:-https://gitlab.com}"
GITLAB_RUNNER_TOKEN="${GITLAB_RUNNER_TOKEN:-${1:-}}"

if [ -z "${GITLAB_RUNNER_TOKEN}" ]; then
  echo "Использование: GITLAB_RUNNER_TOKEN=<glrt-...> $0"
  echo "Либо передайте токен первым аргументом: $0 <glrt-...>"
  echo "Токен создается в GitLab: Settings -> CI/CD -> Runners -> New project runner."
  exit 1
fi

docker exec spbu-gitlab-runner gitlab-runner register \
  --non-interactive \
  --url "${GITLAB_URL}" \
  --token "${GITLAB_RUNNER_TOKEN}" \
  --executor "docker" \
  --docker-image "python:3.12-slim" \
  --docker-privileged \
  --docker-volumes "/certs/client"

echo "Локальный GitLab Runner зарегистрирован. Проверка конфигурации:"
docker exec spbu-gitlab-runner gitlab-runner verify
