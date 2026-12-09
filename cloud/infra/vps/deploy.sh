#!/bin/bash
# Despliegue de la web en la VPS. Lo ejecuta GitHub Actions por SSH con el usuario `deploy`,
# cuya llave en authorized_keys tiene command="/opt/accesscore-web/deploy.sh": esa llave no
# puede ejecutar nada más. El argumento (SSH_ORIGINAL_COMMAND) es el commit a desplegar y la
# entrada estándar trae un token temporal de GHCR (el GITHUB_TOKEN del job, que caduca al
# terminar). El token se usa solo en una configuración temporal de Docker y no se guarda.
set -euo pipefail
umask 077
DIR=/opt/accesscore-web
cd "$DIR"

TAG="${SSH_ORIGINAL_COMMAND:-${1:-}}"
if [[ ! "$TAG" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Uso: deploy.sh <sha del commit (40 hex)>" >&2
  exit 2
fi
IMAGE="$(grep -E '^IMAGE=' .deploy.env | cut -d= -f2)"   # ghcr.io/<dueño>/accesscore-cloud
PREV="$(grep -E '^TAG=' .deploy.env | cut -d= -f2)"        # versión que corre ahora

TMPCONF="$(mktemp -d /tmp/accesscore-docker.XXXXXX)"
export DOCKER_CONFIG="$TMPCONF"
trap 'rm -rf -- "/tmp/${TMPCONF#/tmp/}"' EXIT
if ! read -r -t 10 TOKEN || [ -z "$TOKEN" ]; then
  echo "Falta el token de GHCR en la entrada estándar" >&2
  exit 2
fi
printf '%s' "$TOKEN" | docker login ghcr.io -u deploy --password-stdin >/dev/null
docker pull "$IMAGE:$TAG"
docker logout ghcr.io >/dev/null || true

sed -i "s/^TAG=.*/TAG=$TAG/" .deploy.env
docker compose --env-file .deploy.env up -d --remove-orphans

# Espera a que el contenedor quede sano; si no, regresa a la versión anterior.
estado=none
for _ in $(seq 1 30); do
  estado="$(docker inspect -f '{{.State.Health.Status}}' accesscore-web 2>/dev/null || echo none)"
  [ "$estado" = healthy ] && break
  sleep 3
done
if [ "$estado" != healthy ]; then
  echo "La versión $TAG no quedó sana ($estado); regreso a $PREV" >&2
  docker logs --tail 40 accesscore-web >&2 || true
  sed -i "s/^TAG=.*/TAG=$PREV/" .deploy.env
  docker compose --env-file .deploy.env up -d --remove-orphans
  exit 1
fi

# Conserva solo la imagen actual y la anterior.
# (grep sale con 1 si no hay nada que borrar: con pipefail eso no debe fallar el despliegue.)
docker images "$IMAGE" --format '{{.Tag}}' | { grep -vxE "$TAG|$PREV" || true; } | while read -r viejo; do
  docker rmi "$IMAGE:$viejo" >/dev/null 2>&1 || true
done
echo "Desplegado $TAG"
