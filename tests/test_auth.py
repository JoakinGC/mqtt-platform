"""Authentication: nobody gets in without valid credentials, on any listener."""

import pytest

from conftest import BACKEND, DEVICE_A, raw_connect, password, unique

# MQTT 3.1.1 CONNACK refusals as mapped by paho to MQTT 5 reason codes:
# 4 "Bad user name or password" -> 134, 5 "Not authorized" -> 135
REFUSED = {134, 135}


@pytest.mark.parametrize("tls", [True, False], ids=["tls-8883", "debug-1883"])
def test_anonymous_connection_is_refused(probe, tls):
    rc, _ = probe(None, tls=tls).connect()
    assert rc.is_failure and rc.value in REFUSED, rc


@pytest.mark.parametrize("tls", [True, False], ids=["tls-8883", "debug-1883"])
def test_wrong_password_is_refused(probe, tls):
    rc, _ = probe(DEVICE_A, "definitely-not-the-password", tls=tls).connect()
    assert rc.is_failure and rc.value in REFUSED, rc


def test_unknown_user_is_refused(probe):
    rc, _ = probe(unique("ghost-"), "whatever-password").connect()
    assert rc.is_failure and rc.value in REFUSED, rc


@pytest.mark.parametrize("user", [DEVICE_A, BACKEND])
def test_valid_credentials_are_accepted(probe, user):
    probe(user).connect_ok()


@pytest.mark.parametrize("keepalive", [0, 301])
def test_keepalive_outside_limit_is_refused(keepalive):
    """max_keepalive 300: keepalive 0 ("never") or > 300 must be rejected, so
    dead devices are always detected. Mosquitto answers CONNACK 2."""
    sock, rc = raw_connect(DEVICE_A, password(DEVICE_A), client_id=unique("ka-"),
                           keepalive=keepalive)
    sock.close()
    assert rc == 2, f"expected CONNACK 2 (identifier rejected), got {rc}"
