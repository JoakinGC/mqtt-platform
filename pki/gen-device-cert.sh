#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# PREPARED BUT NOT ACTIVE.
# The broker currently authenticates devices with username/password over
# server-only TLS. Certificates issued by this script are ignored until you
# enable mutual TLS in mosquitto/config/mosquitto.conf (see the commented
# "mTLS" block there and the README section "Per-device certificates").
# ---------------------------------------------------------------------------
#
# Issue a client certificate for one device (CN = device id).
#
#   pki/gen-device-cert.sh <device-id>
#
# Output (git-ignored): pki/out/devices/<id>/{<id>.key,<id>.crt,ca.crt}
source "$(cd "$(dirname "$0")" && pwd)/lib-pki.sh"
load_env
require_ca

[[ $# -eq 1 ]] || die "usage: $0 <device-id>"
id="$1"
validate_username "$id"

dest="$OUT_DIR/devices/$id"
[[ -e "$dest/$id.key" ]] && die "certificate for '$id' already exists in $dest"
mkdir -p "$dest"
chmod 700 "$OUT_DIR" "$OUT_DIR/devices" "$dest"

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$dest/$id.key"
openssl req -new -key "$dest/$id.key" -subj "/CN=${id}" -out "$work/$id.csr"

cat >"$work/ext.cnf" <<EOF
[client]
basicConstraints       = critical, CA:FALSE
keyUsage               = critical, digitalSignature
extendedKeyUsage       = clientAuth
subjectKeyIdentifier   = hash
authorityKeyIdentifier = keyid,issuer
EOF

info "Signing device certificate (CA passphrase required)..."
# shellcheck disable=SC2046
openssl x509 -req -in "$work/$id.csr" -CA "$CA_CRT" -CAkey "$CA_KEY" $(ca_passin) \
  -set_serial "$(random_serial)" -days "$DEVICE_DAYS" -sha256 \
  -extfile "$work/ext.cnf" -extensions client -out "$dest/$id.crt"
install -m 644 "$CA_CRT" "$dest/ca.crt"
chmod 600 "$dest/$id.key"

openssl verify -CAfile "$CA_CRT" "$dest/$id.crt"
info "Device bundle in $dest (flash it to the device, then delete the key from here)."
