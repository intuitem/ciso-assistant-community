#! /bin/bash
set -euo pipefail

EXPECTED_OWNER="1001:1001"
DOCKER_COMPOSE_FILE="./docker-compose-custom.yml"
BACKEND_CHECK_ATTEMPTS=60
BACKEND_CHECK_DELAY_SECONDS=10

# Docker Compose is used when available, then Podman ("podman compose" or
# "podman-compose"). Force a tool with COMPOSE_CMD, e.g.
# COMPOSE_CMD=podman-compose ./docker-compose.sh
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
    for data_dir in caddy_data traefik_data db/pg; do
      if grep -q "\./${data_dir}:" "$DOCKER_COMPOSE_FILE"; then
        mkdir -p "./${data_dir}"
      fi
    done
    echo "Rootless Podman detected: setting ownership of ./db to $EXPECTED_OWNER inside the user namespace"
    podman unshare chown -R "$EXPECTED_OWNER" ./db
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
    if "${COMPOSE[@]}" -f "$DOCKER_COMPOSE_FILE" exec -T backend python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health/', timeout=5)" >/dev/null 2>&1; then
      echo "Backend is ready."
      return
    fi

    if [ "$i" -eq "$BACKEND_CHECK_ATTEMPTS" ]; then
      timeout_seconds=$((BACKEND_CHECK_ATTEMPTS * BACKEND_CHECK_DELAY_SECONDS))
      echo "Backend did not become ready within ${timeout_seconds}s. Recent backend logs:"
      "${COMPOSE[@]}" -f "$DOCKER_COMPOSE_FILE" logs --tail=50 backend
      exit 1
    fi

    sleep "$BACKEND_CHECK_DELAY_SECONDS"
  done
}

detect_compose

if [ ! -f "$DOCKER_COMPOSE_FILE" ]; then
  echo "Docker compose file doesn't exist. Run 'python3 make_config.py' first."
  exit 1
fi

# make_config.py downloads the BunkerWeb template folder. Without it Docker
# would create an empty one and BunkerWeb would start without any route.
# make_config.py also writes SHA256SUMS in it, once its own checks have passed
# (the shell cannot read the template JSON): the folder must match it.
# Returns 1 when the folder is incomplete and 2 when no checksum tool exists:
# without one the folder cannot be checked, so the script stops instead of guessing.
bunkerweb_templates_complete() {
  [ -f ./bunkerweb-templates/plugin.json ] || return 1
  if command -v sha256sum >/dev/null 2>&1; then
    (cd ./bunkerweb-templates && sha256sum -c SHA256SUMS >/dev/null 2>&1)
  elif command -v shasum >/dev/null 2>&1; then
    (cd ./bunkerweb-templates && shasum -a 256 -c SHA256SUMS >/dev/null 2>&1)
  else
    return 2
  fi
}

if grep -q '\./bunkerweb-templates:' "$DOCKER_COMPOSE_FILE"; then
  templates_status=0
  bunkerweb_templates_complete || templates_status=$?
  if [ "$templates_status" -eq 2 ]; then
    echo "Neither sha256sum nor shasum was found, so the BunkerWeb template folder ./bunkerweb-templates cannot be checked. Install one of them and run this script again."
    exit 1
  elif [ "$templates_status" -ne 0 ]; then
    echo "The BunkerWeb template folder ./bunkerweb-templates is missing or incomplete. Run 'python3 make_config.py' again."
    exit 1
  fi
fi

if [ -d ./db ]; then
  echo "The database seems already created. You should launch '${COMPOSE[*]} up -d' instead."
  if uses_rootless_podman; then
    # the files belong to a subordinate UID: a plain rm is denied
    echo "For a clean start, run '${COMPOSE[*]} down', remove the db folder with 'podman unshare rm -rf ./db' and start over"
  else
    echo "For a clean start, you can remove the db folder, and then run '${COMPOSE[*]} down' and start over"
  fi
  exit 1
fi

cp "$DOCKER_COMPOSE_FILE" ../docker-compose.yml

mkdir -p ./db
fix_db_ownership
warn_podman_healthchecks

echo "Using compose tool: \"${COMPOSE[*]}\""
echo "Starting CISO Assistant services..."
"${COMPOSE[@]}" -f "$DOCKER_COMPOSE_FILE" pull
echo "Waiting for CISO Assistant backend to be ready, please wait ..."
"${COMPOSE[@]}" -f "$DOCKER_COMPOSE_FILE" up -d

wait_for_backend

echo "Creating superuser..."
"${COMPOSE[@]}" -f "$DOCKER_COMPOSE_FILE" exec backend python manage.py createsuperuser

echo -e "Initialization complete!"
echo "You can now access CISO Assistant at https://localhost:8443 (or the host:port you've specified)"
