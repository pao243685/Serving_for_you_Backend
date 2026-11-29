#!/usr/bin/env bash
# Lo ejecuta GitHub Actions por SSH:  bash /opt/sfy/deploy.sh <tag-de-la-imagen> [usuario-docker-hub]
# Descarga la imagen nueva, reinicia el backend y, si no responde, vuelve a la versión anterior.
# La base de datos la despliega su propio repositorio (contenedor sfy-db en la red sfy-red).
set -euo pipefail
cd /opt/sfy

NEW_TAG="${1:?Uso: deploy.sh <tag> [usuario-docker-hub]}"
HUB_USER="${2:-}"

set_env() {   # set_env CLAVE VALOR  -> actualiza o agrega la línea en .env
  touch .env
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
get_env() { grep -E "^$1=" .env | head -n1 | cut -d= -f2- || true; }

# El usuario de Docker Hub lo manda el pipeline (variable DOCKERHUB_USERNAME de GitHub)
if [ -n "$HUB_USER" ]; then set_env DOCKERHUB_USER "$HUB_USER"; fi

# La base vive en otro repositorio (serving-f-u): debe estar desplegada antes que el backend
if [ "$(docker inspect -f '{{.State.Running}}' sfy-db 2>/dev/null)" != true ]; then
  echo "!! La base (contenedor sfy-db) no está corriendo." >&2
  echo "   Despliega primero el repositorio de la BD: https://github.com/Derek-Ortiz/serving-f-u" >&2
  exit 1
fi

PREV_TAG="$(get_env BACKEND_TAG)"; PREV_TAG="${PREV_TAG:-latest}"
REPO="$(get_env DOCKERHUB_USER)/sfy-backend"

# Migraciones de la BD (db/migraciones/*.sql): son idempotentes y solo agregan cosas, así que
# la versión anterior del backend sigue funcionando si hay que volver atrás. Se aplican antes
# de tocar el backend: si una falla, el despliegue se detiene y todo queda como estaba.
docker compose up -d db
for _ in $(seq 1 30); do
  if docker compose exec -T db pg_isready -h 127.0.0.1 -U postgres -d serving >/dev/null 2>&1; then break; fi
  sleep 2
done
for f in db/migraciones/*.sql; do
  [ -e "$f" ] || continue
  echo ">> Migración $f"
  docker compose exec -T db psql -v ON_ERROR_STOP=1 -q -U postgres -d serving < "$f"
done

echo ">> Desplegando $REPO:$NEW_TAG (anterior: $PREV_TAG)"
set_env BACKEND_TAG "$NEW_TAG"
docker compose pull backend
docker compose up -d --remove-orphans

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo ">> OK: el backend responde"
    # Conserva solo la versión nueva, la anterior (por si hay que volver) y latest
    docker images --format '{{.Repository}}:{{.Tag}}' "$REPO" \
      | grep -v -e ":$NEW_TAG$" -e ":$PREV_TAG$" -e ":latest$" | xargs -r docker rmi || true
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 2
done

echo "!! El backend no respondió. Volviendo a $PREV_TAG" >&2
docker compose logs --tail=40 backend >&2 || true
set_env BACKEND_TAG "$PREV_TAG"
docker compose up -d backend || true
exit 1
