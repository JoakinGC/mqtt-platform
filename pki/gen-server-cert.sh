#!/usr/bin/env bash
# Issue a NEW broker certificate signed by the private CA. The CA itself is
# not modified. SANs come from SERVER_DNS_NAMES / SERVER_IPS in .env.
#
#   pki/gen-server-cert.sh          # generate + install into mosquitto/certs/
#
# Prefer pki/renew-server-cert.sh, which also restarts the broker.
source "$(cd "$(dirname "$0")" && pwd)/lib-pki.sh"
load_env
require_ca

san=()
for n in ${SERVER_DNS_NAMES:-}; do
  [[ "$n" =~ ^[A-Za-z0-9.-]+$ ]] || die "invalid DNS name in SERVER_DNS_NAMES: $n"
  san+=("DNS:$n")
done
for ip in ${SERVER_IPS:-}; do
  [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ || "$ip" =~ ^[0-9A-Fa-f:]+$ ]] \
    || die "invalid IP in SERVER_IPS: $ip"
  san+=("IP:$ip")
done
((${#san[@]})) || die "SERVER_DNS_NAMES and SERVER_IPS are both empty."
san_csv="$(IFS=,; echo "${san[*]}")"

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT

info "Generating server key (RSA ${SERVER_KEY_BITS}, unencrypted so Mosquitto can start unattended)..."
openssl genpkey -algorithm RSA -pkeyopt "rsa_keygen_bits:${SERVER_KEY_BITS}" \
  -out "$work/server.key"
openssl req -new -key "$work/server.key" -subj "/CN=${SERVER_CN}" -out "$work/server.csr"

cat >"$work/ext.cnf" <<EOF
[server]
basicConstraints       = critical, CA:FALSE
keyUsage               = critical, digitalSignature, keyEncipherment
extendedKeyUsage       = serverAuth
subjectKeyIdentifier   = hash
authorityKeyIdentifier = keyid,issuer
subjectAltName         = ${san_csv}
EOF

info "Signing with the CA (you will be asked for the CA passphrase)..."
# shellcheck disable=SC2046
openssl x509 -req -in "$work/server.csr" -CA "$CA_CRT" -CAkey "$CA_KEY" $(ca_passin) \
  -set_serial "$(random_serial)" -days "$SERVER_DAYS" -sha256 \
  -extfile "$work/ext.cnf" -extensions server -out "$work/server.crt"

openssl verify -CAfile "$CA_CRT" "$work/server.crt" >/dev/null \
  || die "issued certificate does not verify against the CA"

# Install: key 0600, certs 0644. mv is atomic within the same filesystem.
mkdir -p "$CERTS_DIR"
install -m 600 "$work/server.key" "$CERTS_DIR/.server.key.new"
install -m 644 "$work/server.crt" "$CERTS_DIR/.server.crt.new"
install -m 644 "$CA_CRT"          "$CERTS_DIR/.ca.crt.new"
mv -f "$CERTS_DIR/.server.key.new" "$CERTS_DIR/server.key"
mv -f "$CERTS_DIR/.server.crt.new" "$CERTS_DIR/server.crt"
mv -f "$CERTS_DIR/.ca.crt.new"     "$CERTS_DIR/ca.crt"

info "Installed mosquitto/certs/server.{crt,key} and ca.crt"
openssl x509 -in "$CERTS_DIR/server.crt" -noout -subject -enddate -ext subjectAltName
