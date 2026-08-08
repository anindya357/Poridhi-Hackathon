#!/usr/bin/env sh
set -eu

: "${DEPLOY_ROOT:?DEPLOY_ROOT is required}"
: "${RELEASE_SHA:?RELEASE_SHA is required}"
: "${LOCAL_HEALTH_URL:?LOCAL_HEALTH_URL is required}"

RELEASE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CURRENT_LINK="$DEPLOY_ROOT/current"
PREVIOUS_LINK="$DEPLOY_ROOT/previous"
previous_release=""

if [ -L "$CURRENT_LINK" ]; then
  previous_release=$(readlink -f "$CURRENT_LINK" || true)
fi

wait_for_health() {
  health_url=$1
  attempts=$2
  attempt=1
  while [ "$attempt" -le "$attempts" ]; do
    if curl --fail --silent --show-error --max-time 5 "$health_url" >/dev/null; then
      return 0
    fi
    sleep 5
    attempt=$((attempt + 1))
  done
  return 1
}

restore_previous_release() {
  exit_code=$?
  trap - EXIT INT TERM HUP
  if [ "$exit_code" -ne 0 ] && [ -n "$previous_release" ] && [ -d "$previous_release" ]; then
    echo "Deployment failed; restoring $previous_release" >&2
    cd "$previous_release"
    docker compose up -d --build --remove-orphans || true
    if wait_for_health "$LOCAL_HEALTH_URL" 12; then
      ln -sfn "$previous_release" "$CURRENT_LINK"
    fi
  fi
  exit "$exit_code"
}

trap restore_previous_release EXIT
trap 'exit 130' INT TERM HUP

test -f "$RELEASE_DIR/.env"
test "$RELEASE_DIR" = "$DEPLOY_ROOT/releases/$RELEASE_SHA"
mkdir -p "$DEPLOY_ROOT/releases"

cd "$RELEASE_DIR"
docker compose config --quiet
docker compose pull postgres redis gateway nginx
docker compose build --pull backend worker frontend
docker compose up -d --remove-orphans

wait_for_health "$LOCAL_HEALTH_URL" 24
if [ -n "${PUBLIC_HEALTH_URL:-}" ]; then
  wait_for_health "$PUBLIC_HEALTH_URL" 12
fi

if [ -n "$previous_release" ] && [ "$previous_release" != "$RELEASE_DIR" ]; then
  ln -sfn "$previous_release" "$PREVIOUS_LINK"
fi
ln -sfn "$RELEASE_DIR" "$CURRENT_LINK"
printf '%s\n' "$RELEASE_SHA" > "$DEPLOY_ROOT/last_successful_release"

trap - EXIT INT TERM HUP
echo "Deployment $RELEASE_SHA is healthy."
