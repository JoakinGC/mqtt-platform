#!/usr/bin/env bash
# Create (or rotate the password of) an MQTT user: one per device, plus the
# backend user (BACKEND_USER in .env, default "backend").
#
#   scripts/add-user.sh <username>                   # random password, shown once
#   scripts/add-user.sh <username> --save            # random password -> secrets/<username>.pass
#   scripts/add-user.sh <username> --password-stdin  # read password from stdin
#
# The password is hashed (PBKDF2-SHA512) into mosquitto/config/passwd by
# mosquitto_passwd running inside the pinned broker image. It is passed via
# stdin, never as a command-line argument (would be visible in `ps`).
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
load_env

usage() { die "usage: $0 <username> [--save] [--password-stdin]"; }
[[ $# -ge 1 ]] || usage
user="$1"; shift
save=0; from_stdin=0
for arg in "$@"; do
  case "$arg" in
    --save) save=1 ;;
    --password-stdin) from_stdin=1 ;;
    *) usage ;;
  esac
done
validate_username "$user"

if ((from_stdin)); then
  IFS= read -r password || true
  [[ ${#password} -ge 12 ]] || die "password must be at least 12 characters"
else
  # 144 random bits, URL-safe base64 (24 chars): easy to paste into firmware.
  password="$(openssl rand -base64 18 | tr '+/' '-_')"
fi

umask 077
[[ -f "$PASSWD_FILE" ]] || : >"$PASSWD_FILE"
chmod 600 "$PASSWD_FILE"
existed=0
grep -q "^${user}:" "$PASSWD_FILE" && existed=1

printf '%s\n%s\n' "$password" "$password" | docker run --rm -i \
  --network none --user "${PUID}:${PGID}" --cap-drop ALL \
  -v "$CONFIG_DIR:/cfg" "$MOSQUITTO_IMAGE" \
  mosquitto_passwd /cfg/passwd "$user" >/dev/null

if ((existed)); then info "Password ROTATED for '$user'."; else info "User '$user' created."; fi

if ((save)); then
  mkdir -p "$SECRETS_DIR"; chmod 700 "$SECRETS_DIR"
  printf '%s' "$password" >"$SECRETS_DIR/$user.pass"
  chmod 600 "$SECRETS_DIR/$user.pass"
  info "Password saved to secrets/$user.pass (git-ignored, mode 600)."
elif ((! from_stdin)); then
  echo
  echo "  username: $user"
  echo "  password: $password"
  echo
  echo "  Shown ONCE. Store it in your password manager / device config now."
fi

if [[ "$user" == "${BACKEND_USER:-backend}" ]]; then
  info "'$user' is the backend user: reads ${TOPIC_PREFIX}/#, writes ${TOPIC_PREFIX}/+/cmd"
else
  info "Device topics: ${TOPIC_PREFIX}/$user/{telemetry,status} (write), ${TOPIC_PREFIX}/$user/cmd (read)"
fi
reload_broker
