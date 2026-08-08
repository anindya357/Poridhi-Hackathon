#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
COMPOSE_FILE="$SCRIPT_DIR/../docker-compose.test.yml"

cleanup() {
  docker compose -f "$COMPOSE_FILE" down --volumes --remove-orphans
}
trap cleanup EXIT INT TERM

docker compose -f "$COMPOSE_FILE" build backend-tests frontend-tests
docker compose -f "$COMPOSE_FILE" up -d --wait postgres gateway redis
docker compose -f "$COMPOSE_FILE" run --rm --no-deps backend-tests
docker compose -f "$COMPOSE_FILE" run --rm --no-deps frontend-tests
