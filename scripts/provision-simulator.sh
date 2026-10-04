#!/usr/bin/env bash
# Create MQTT users sim-001..sim-NNN for the simulator, with random passwords
# saved to secrets/ (git-ignored). Existing users are left untouched.
#
#   scripts/provision-simulator.sh [N]     (default 3)
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
load_env

n="${1:-3}"
[[ "$n" =~ ^[0-9]+$ && "$n" -ge 1 && "$n" -le 999 ]] || die "N must be 1..999"
prefix="${SIM_USER_PREFIX:-sim-}"

for i in $(seq 1 "$n"); do
  user="$(printf '%s%03d' "$prefix" "$i")"
  if [[ -f "$SECRETS_DIR/$user.pass" ]] && grep -q "^${user}:" "$PASSWD_FILE" 2>/dev/null; then
    info "$user already provisioned"
  else
    "$ROOT_DIR/scripts/add-user.sh" "$user" --save | grep -E "created|ROTATED"
  fi
done
reload_broker
