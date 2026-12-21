#! /usr/bin/env bash
set -euo pipefail

DB_FILE="db/ciso-assistant.sqlite3"
BACKUP_FILE="ciso-assistant-backup.sqlite3"

# Docker Compose is used when available, then Podman ("podman compose" or
# "podman-compose"). Force a tool with COMPOSE_CMD, e.g.
# COMPOSE_CMD=podman-compose ./update-ciso-assistant.sh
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

detect_compose

# Backup the database
if [ ! -f "$DB_FILE" ]; then
  echo "Error: No database found, please initialize CISO Assistant first"
  exit 1
else
  # with rootless Podman, the database belongs to a subordinate UID of the user
  if cp "$DB_FILE" "$BACKUP_FILE" 2>/dev/null; then
    :
  elif [ "$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null)" = "true" ]; then
    podman unshare cp "$DB_FILE" "$BACKUP_FILE"
  else
    cp "$DB_FILE" "$BACKUP_FILE"
  fi
  echo "Backup of the database created in $BACKUP_FILE"
fi

# Stop and clean the containers
# down also removes the project network: if a foreign container still uses it,
# carry on so the services come back up on the existing network
"${COMPOSE[@]}" down || echo "Warning: '${COMPOSE[*]} down' did not complete, restarting the services anyway"

# note: the rmi trick is not needed anymore since we move to always pull policy
# Start the containers
"${COMPOSE[@]}" up -d
echo "CISO assistant updated successfully"
