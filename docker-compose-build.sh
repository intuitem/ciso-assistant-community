#!/usr/bin/env bash
set -euo pipefail

DOCKER_COMPOSE_FILE="docker-compose-build.yml"
EXPECTED_OWNER="1001:1001"
BACKEND_CHECK_ATTEMPTS=60
BACKEND_CHECK_DELAY_SECONDS=10
UNKNOWN_ARGUMENTS=()

while (($#)); do
  case "$1" in
    -f)
      shift
      if (($# == 0)); then
        printf 'Argument -f requires a compose file path.\n' >&2
        exit 1
      fi
      DOCKER_COMPOSE_FILE="$1"
      ;;
    *)
      UNKNOWN_ARGUMENTS+=("$1")
      ;;
  esac
  shift
done

if ((${#UNKNOWN_ARGUMENTS[@]} > 0)); then
  printf 'Unknown argument(s): %s. Supported arguments: -f <compose-file>.\n' "${UNKNOWN_ARGUMENTS[*]}" >&2
  exit 1
fi

prepare_meta_file() {
  VERSION=$(git describe --tags --always)
  BUILD=$(git rev-parse --short HEAD)
  echo "CISO_ASSISTANT_VERSION=${VERSION}" >.meta
  echo "CISO_ASSISTANT_BUILD=${BUILD}" >>.meta
  cp .meta ./backend/ciso_assistant/.meta
  cp .meta ./backend/.meta
}

# Docker Compose is used when available, then Podman ("podman compose" or
# "podman-compose"). Force a tool with COMPOSE_CMD, e.g.
# COMPOSE_CMD=podman-compose ./docker-compose-build.sh
detect_compose() {
  if [ -n "${COMPOSE_CMD:-}" ]; then
    read -r -a COMPOSE <<<"$COMPOSE_CMD"
  elif command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
  elif command -v podman >/dev/null 2>&1 && podman compose version >/dev/null 2>&1; then
    COMPOSE=(podman compose)
  elif command -v podman-compose >/dev/null 2>&1; then
    COMPOSE=(podman-compose)
  else
    echo "No compose tool found. Install Docker Compose, or Podman with podman-compose."
    exit 1
  fi
}

# "docker" may also be the podman-docker shim
uses_podman() {
  case "${COMPOSE[0]##*/}" in
    podman | podman-compose) return 0 ;;
  esac
  docker --version 2>/dev/null | grep -qi podman
}

uses_rootless_podman() {
  uses_podman && [ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null)" = "true" ]
}

# On macOS, GNU stat (-c) is not available by default. We use this as a simple
# Linux detector and skip chown on macOS (Docker Desktop emulates ownership).
is_linux_gnu_stat() {
  stat -c '%u:%g' . >/dev/null 2>&1
}

get_owner_linux() {
  stat -c '%u:%g' "$1"
}

fix_db_ownership() {
  if uses_rootless_podman; then
    # Rootless Podman maps container UIDs to the user's subordinate range: chown
    # from inside the user namespace so 1001 is the container's 1001.
    # Podman does not always create missing bind mount sources like Docker does.
    echo "Rootless Podman detected: setting ownership of ./db to $EXPECTED_OWNER inside the user namespace"
    podman unshare chown -R "$EXPECTED_OWNER" ./db
    # created after the chown, inside the user namespace (the host user can no
    # longer write to ./db): it belongs to container root, which Caddy runs as
    podman unshare mkdir -p ./db/caddy
  elif is_linux_gnu_stat; then
    DB_OWNER="$(get_owner_linux ./db)"
    if [ "$DB_OWNER" != "$EXPECTED_OWNER" ]; then
      echo "Fixing ownership of ./db (was $DB_OWNER, expected $EXPECTED_OWNER)"
      if ! chown -R "$EXPECTED_OWNER" ./db 2>/dev/null; then
        echo "chown failed, retrying with sudo..."
        sudo chown -R "$EXPECTED_OWNER" ./db
      fi
    fi
  else
    echo "Non-Linux (no GNU stat detected): skipping ownership fix for ./db"
  fi
}

# Rootless Podman runs healthchecks from systemd user timers: without a user
# session, the services waiting for a healthy backend never start
warn_podman_healthchecks() {
  if uses_rootless_podman && ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "Warning: no systemd user session found, Podman will not run the healthchecks and '${COMPOSE[*]} up' will wait for the backend forever."
    echo "Open a regular login session, or run 'loginctl enable-linger $USER' and log in again."
  fi
}

wait_for_backend() {
  for i in $(seq 1 "$BACKEND_CHECK_ATTEMPTS"); do
    if "${COMPOSE[@]}" -f "${DOCKER_COMPOSE_FILE}" exec -T backend python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health/', timeout=5)" >/dev/null 2>&1; then
      echo "Backend is ready."
      return
    fi

    if [ "$i" -eq "$BACKEND_CHECK_ATTEMPTS" ]; then
      timeout_seconds=$((BACKEND_CHECK_ATTEMPTS * BACKEND_CHECK_DELAY_SECONDS))
      echo "Backend did not become ready within ${timeout_seconds}s. Recent backend logs:"
      "${COMPOSE[@]}" -f "${DOCKER_COMPOSE_FILE}" logs --tail=50 backend
      exit 1
    fi

    sleep "$BACKEND_CHECK_DELAY_SECONDS"
  done
}

detect_compose

# Enable BuildKit for faster builds (ignored by Podman, whose Buildah backend
# supports the same Dockerfile features)
export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1

echo "Using compose tool: \"${COMPOSE[*]}\""
echo "Using Docker Compose file: \"${DOCKER_COMPOSE_FILE}\""

# Check if database already exists
if [ -f db/ciso-assistant.sqlite3 ]; then
  echo "The database seems already created."
  echo "For successive runs, you can now use '${COMPOSE[*]} -f ${DOCKER_COMPOSE_FILE} up'."
else
  prepare_meta_file

  echo "Building containers..."
  "${COMPOSE[@]}" -f "${DOCKER_COMPOSE_FILE}" build --pull

  mkdir -p ./db
  fix_db_ownership
  warn_podman_healthchecks

  echo "Starting services..."
  "${COMPOSE[@]}" -f "${DOCKER_COMPOSE_FILE}" up -d

  echo "Waiting for CISO Assistant backend to be ready, please wait ..."
  wait_for_backend

  echo "Initialize your superuser account..."
  "${COMPOSE[@]}" -f "${DOCKER_COMPOSE_FILE}" exec backend python manage.py createsuperuser

  echo "🚀 CISO Assistant is ready!"
  echo "Connect to CISO Assistant on https://localhost:8443"
  echo "For successive runs, you can now use '${COMPOSE[*]} -f ${DOCKER_COMPOSE_FILE} up'."
fi
