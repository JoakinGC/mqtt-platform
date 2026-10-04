#!/usr/bin/env bash
# Create the private Certificate Authority (run ONCE per installation).
#
#   pki/gen-ca.sh
#
# Produces (git-ignored):
#   pki/ca/ca.key  RSA key, encrypted with AES-256 under a passphrase you type
#   pki/ca/ca.crt  self-signed CA certificate (public; devices need it)
#
# The CA key is never mounted into any container. Store the passphrase in a
# password manager: without it you cannot issue or renew certificates.
source "$(cd "$(dirname "$0")" && pwd)/lib-pki.sh"
load_env

[[ -e "$CA_KEY" ]] && die "CA already exists ($CA_KEY). Refusing to overwrite.
Delete pki/ca/ manually only if you really want a new CA (all devices will
need the new ca.crt)."

mkdir -p "$CA_DIR"
chmod 700 "$CA_DIR"

info "Generating CA private key (RSA ${CA_KEY_BITS}, AES-256 encrypted)..."
pass_out=()
[[ -n "${CA_PASSPHRASE:-}" ]] && pass_out=(-pass env:CA_PASSPHRASE)
openssl genpkey -algorithm RSA -pkeyopt "rsa_keygen_bits:${CA_KEY_BITS}" \
  -aes256 "${pass_out[@]}" -out "$CA_KEY"
chmod 600 "$CA_KEY"

cnf="$(mktemp)"; trap 'rm -f "$cnf"' EXIT
cat >"$cnf" <<EOF
[req]
distinguished_name = dn
prompt             = no
x509_extensions    = v3_ca
[dn]
CN = ${CA_CN}
[v3_ca]
basicConstraints       = critical, CA:TRUE, pathlen:0
keyUsage               = critical, keyCertSign, cRLSign
subjectKeyIdentifier   = hash
authorityKeyIdentifier = keyid:always
EOF

info "Self-signing CA certificate (${CA_DAYS} days)..."
# shellcheck disable=SC2046
openssl req -x509 -new -config "$cnf" -key "$CA_KEY" $(ca_passin) \
  -sha256 -days "$CA_DAYS" -set_serial "$(random_serial)" -out "$CA_CRT"
chmod 644 "$CA_CRT"

info "CA ready:"
openssl x509 -in "$CA_CRT" -noout -subject -enddate -fingerprint -sha256
