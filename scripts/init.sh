#!/usr/bin/env bash
# First-time setup on a host. Safe to re-run: never overwrites an existing .env.
#
#   scripts/init.sh
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"

umask 077

if [[ ! -f "$ROOT_DIR/.env" ]]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  chmod 600 "$ROOT_DIR/.env"
  sed -i "s/^PUID=.*/PUID=$(id -u)/; s/^PGID=.*/PGID=$(id -g)/" "$ROOT_DIR/.env"

  # Primary LAN IP = source address of the default route. Added as SAN so LAN
  # clients can connect by IP. Review SERVER_IPS / SERVER_DNS_NAMES afterwards.
  lan_ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')"
  if [[ -n "$lan_ip" ]]; then
    sed -i "s/^SERVER_IPS=.*/SERVER_IPS=\"127.0.0.1 ${lan_ip}\"/" "$ROOT_DIR/.env"
  fi
  sed -i "s/^SERVER_DNS_NAMES=.*/SERVER_DNS_NAMES=\"localhost $(hostname).local\"/" "$ROOT_DIR/.env"
  info "Created .env (PUID=$(id -u), LAN IP=${lan_ip:-unknown}). Review it before continuing."
else
  info ".env already exists; leaving it untouched."
fi

mkdir -p "$CERTS_DIR" "$ROOT_DIR/mosquitto/data" "$ROOT_DIR/mosquitto/log" "$SECRETS_DIR"
chmod 700 "$CERTS_DIR" "$SECRETS_DIR"
chmod 755 "$ROOT_DIR/mosquitto/data" "$ROOT_DIR/mosquitto/log"

# Empty password file (Mosquitto refuses to start without it) and ACL.
[[ -f "$PASSWD_FILE" ]] || : >"$PASSWD_FILE"
chmod 600 "$PASSWD_FILE"
"$ROOT_DIR/scripts/render-acl.sh"
