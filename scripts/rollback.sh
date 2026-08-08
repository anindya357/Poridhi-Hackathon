#!/usr/bin/env sh
set -eu

: "${DEPLOY_ROOT:?DEPLOY_ROOT is required}"
: "${LOCAL_HEALTH_URL:?LOCAL_HEALTH_URL is required}"

CURRENT_LINK="$DEPLOY_ROOT/current"
PREVIOUS_LINK="$DEPLOY_ROOT/previous"
current_release=$(readlink -f "$CURRENT_LINK" || true)
previous_release=$(readlink -f "$PREVIOUS_LINK" || true)

if [ -z "$previous_release" ] || [ ! -d "$previous_release" ]; then
  echo "No previous healthy release is available." >&2
  exit 1
fi

cd "$previous_release"
test -f .env
docker compose config --quiet
docker compose up -d --build --remove-orphans

attempt=1
while [ "$attempt" -le 24 ]; do
  if curl --fail --silent --show-error --max-time 5 "$LOCAL_HEALTH_URL" >/dev/null; then
    if [ -n "$current_release" ] && [ -d "$current_release" ]; then
      ln -sfn "$current_release" "$PREVIOUS_LINK"
    fi
    ln -sfn "$previous_release" "$CURRENT_LINK"
    basename "$previous_release" > "$DEPLOY_ROOT/last_successful_release"
    echo "Rollback to $previous_release is healthy."
    exit 0
  fi
  sleep 5
  attempt=$((attempt + 1))
done

echo "Rollback health verification failed." >&2
exit 1
