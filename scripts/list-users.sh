#!/usr/bin/env bash
# List MQTT usernames (never prints hashes).
#
#   scripts/list-users.sh
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
[[ -f "$PASSWD_FILE" ]] || die "no password file yet"
cut -d: -f1 "$PASSWD_FILE" | sort
