# PKI helpers. Source it, don't execute it.
# shellcheck shell=bash
# shellcheck disable=SC2034  # variables are used by the scripts that source this

# shellcheck source=../scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../scripts/lib.sh"

CA_DIR="$ROOT_DIR/pki/ca"      # git-ignored; ca.key NEVER leaves this dir
OUT_DIR="$ROOT_DIR/pki/out"    # git-ignored; device bundles
CA_KEY="$CA_DIR/ca.key"
CA_CRT="$CA_DIR/ca.crt"

# Everything created from here on is private to the current user (0600/0700).
umask 077

# If CA_PASSPHRASE is exported, use it (handy for automation); otherwise
# openssl prompts on the terminal, which keeps it out of shell history.
ca_passin() {
  if [[ -n "${CA_PASSPHRASE:-}" ]]; then echo "-passin env:CA_PASSPHRASE"; fi
}

require_ca() {
  [[ -f "$CA_KEY" && -f "$CA_CRT" ]] || die "CA not found in pki/ca/. Run pki/gen-ca.sh first."
}

# 128-bit random serial: avoids keeping a serial file and makes serials
# unpredictable.
random_serial() { echo "0x$(openssl rand -hex 16)"; }
