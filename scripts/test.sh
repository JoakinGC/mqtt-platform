#!/usr/bin/env bash
# Run the integration test-suite against the running broker.
#
#   scripts/test.sh                # all tests
#   scripts/test.sh -k acl -v      # extra args go to pytest
#   KEEP_TEST_USERS=1 scripts/test.sh
#
# Creates the users test-dev-01 / test-dev-02 (random passwords in secrets/)
# and removes them afterwards. Requires the backend user with a saved
# password: scripts/add-user.sh backend --save
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
load_env

broker_running || die "broker is not running: docker compose up -d"
[[ -f "$SECRETS_DIR/${BACKEND_USER}.pass" ]] \
  || die "secrets/${BACKEND_USER}.pass missing. Tests need the backend password:
  scripts/add-user.sh ${BACKEND_USER} --save   (note: rotates its password)"

test_users=(test-dev-01 test-dev-02)
for u in "${test_users[@]}"; do
  "$ROOT_DIR/scripts/add-user.sh" "$u" --save >/dev/null
done
info "Test users ready: ${test_users[*]}"

cleanup() {
  if [[ "${KEEP_TEST_USERS:-0}" != 1 ]]; then
    for u in "${test_users[@]}"; do
      "$ROOT_DIR/scripts/remove-user.sh" "$u" >/dev/null || true
    done
    info "Test users removed."
  fi
}
trap cleanup EXIT

# Not `exec`: we need the EXIT trap to run after pytest.
set +e
(run_tools python -m pytest -c tests/pytest.ini --rootdir tests tests "$@")
