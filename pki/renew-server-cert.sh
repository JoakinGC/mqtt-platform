#!/usr/bin/env bash
# One-shot: re-issue the broker certificate with the current SANs from .env,
# restart Mosquitto and check the TLS handshake. The CA is NOT touched, so
# devices keep working with the same ca.crt.
#
#   pki/renew-server-cert.sh
source "$(cd "$(dirname "$0")" && pwd)/lib-pki.sh"

"$ROOT_DIR/pki/gen-server-cert.sh"
load_env

if broker_running; then
  info "Restarting broker to load the new certificate..."
  (cd "$ROOT_DIR" && docker compose restart mosquitto >/dev/null)
  for _ in $(seq 1 20); do
    openssl s_client -connect "127.0.0.1:${MQTT_TLS_PORT}" -servername localhost \
      -CAfile "$CA_CRT" -verify_return_error </dev/null >/dev/null 2>&1 && break
    sleep 0.5
  done
  info "Certificate now served on port ${MQTT_TLS_PORT}:"
  openssl s_client -connect "127.0.0.1:${MQTT_TLS_PORT}" -servername localhost \
    -CAfile "$CA_CRT" -verify_return_error </dev/null 2>/dev/null \
    | openssl x509 -noout -subject -enddate -ext subjectAltName
else
  info "Broker not running; the new certificate is used on next start."
fi
