#!/usr/bin/env bash
# Delete an MQTT user (and its saved password, if any).
# Note: an already-connected client keeps its session until it reconnects;
# restart the broker to kick it immediately.
#
#   scripts/remove-user.sh <username>
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
load_env

[[ $# -eq 1 ]] || die "usage: $0 <username>"
user="$1"
validate_username "$user"
grep -q "^${user}:" "$PASSWD_FILE" 2>/dev/null || die "user '$user' not found"

docker run --rm --network none --user "${PUID}:${PGID}" --cap-drop ALL \
  -v "$CONFIG_DIR:/cfg" "$MOSQUITTO_IMAGE" \
  mosquitto_passwd -D /cfg/passwd "$user"
rm -f "$SECRETS_DIR/$user.pass"
info "User '$user' removed."
reload_broker
