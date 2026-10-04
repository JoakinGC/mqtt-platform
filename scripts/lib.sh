# Shared helpers. Source it, don't execute it.
# shellcheck shell=bash
# shellcheck disable=SC2034  # variables are used by the scripts that source this

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_DIR="$ROOT_DIR/mosquitto/config"
CERTS_DIR="$ROOT_DIR/mosquitto/certs"
SECRETS_DIR="$ROOT_DIR/secrets"
PASSWD_FILE="$CONFIG_DIR/passwd"

die()  { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }

load_env() {
  [[ -f "$ROOT_DIR/.env" ]] || die ".env not found. Run scripts/init.sh first."
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
}

# Device IDs become MQTT usernames AND topic levels, so they must not contain
# MQTT wildcards (+ #), separators (/) or anything else surprising.
validate_username() {
  [[ "$1" =~ ^[A-Za-z0-9_-]{1,64}$ ]] \
    || die "invalid name '$1' (allowed: A-Z a-z 0-9 _ -, max 64 chars)"
}

broker_running() {
  [[ -n "$(cd "$ROOT_DIR" && docker compose ps -q --status running mosquitto 2>/dev/null)" ]]
}

# SIGHUP makes Mosquitto re-read password_file and acl_file without dropping
# existing connections.
reload_broker() {
  if broker_running; then
    (cd "$ROOT_DIR" && docker compose kill -s SIGHUP mosquitto >/dev/null 2>&1)
    info "Broker reloaded (SIGHUP)."
  else
    info "Broker not running; changes apply on next start."
  fi
}

# Build the tools image with plain `docker build` (avoids depending on how
# `docker compose build` locates buildx), then run it via compose.
run_tools() {
  load_env
  (cd "$ROOT_DIR" && docker build -q -f tools/Dockerfile \
    --build-arg PYTHON_IMAGE="$PYTHON_IMAGE" -t mqtt-platform-tools:local . >/dev/null)
  cd "$ROOT_DIR"
  exec docker compose --profile tools run --rm \
    -e MQTT_CAFILE=/app/ca.crt -e SECRETS_DIR=/app/secrets tools "$@"
}
