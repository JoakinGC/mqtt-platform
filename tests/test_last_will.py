"""Last Will: when a device vanishes, its status flips to "offline" (retained)."""

import subprocess
import sys
import textwrap
import time

import pytest

from conftest import (BACKEND, CAFILE, DEVICE_A, HOST, TLS_PORT, WAIT, password,
                      raw_connect, topic, unique)

STATUS = topic(DEVICE_A, "status")


@pytest.fixture
def clean_status(probe):
    """Clear the retained status before and after (empty retained = delete)."""
    def clear():
        p = probe(DEVICE_A)
        p.connect_ok()
        p.publish(STATUS, b"", retain=True)
        p.close()
    clear()
    yield
    clear()


def test_will_fires_when_device_process_is_killed(backend, clean_status):
    """kill -9 the device: TCP closes without an MQTT DISCONNECT."""
    backend.subscribe(STATUS)
    device = textwrap.dedent(f"""
        import sys, time, ssl, paho.mqtt.client as mqtt
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="{unique('lwt-')}")
        c.username_pw_set({DEVICE_A!r}, {password(DEVICE_A)!r})
        c.tls_set_context(ssl.create_default_context(cafile=sys.argv[1]))
        c.will_set({STATUS!r}, "offline", qos=1, retain=True)
        c.connect(sys.argv[2], int(sys.argv[3]), keepalive=30)
        c.loop_start()
        c.publish({STATUS!r}, "online", qos=1, retain=True).wait_for_publish(5)
        print("READY", flush=True)
        time.sleep(60)
    """)
    proc = subprocess.Popen([sys.executable, "-c", device, CAFILE, HOST, str(TLS_PORT)],
                            stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "READY"
        backend.expect(STATUS, "online")
        proc.kill()  # SIGKILL: no chance to say goodbye
        started = time.monotonic()
        backend.expect(STATUS, "offline")
        assert time.monotonic() - started < WAIT
    finally:
        proc.kill()
        proc.wait()


def test_will_fires_on_keepalive_timeout(backend, clean_status):
    """Device goes silent but the TCP connection stays open (power loss, Wi-Fi
    gone): the broker must notice after 1.5 x keepalive and publish the will."""
    backend.subscribe(STATUS)
    sock, rc = raw_connect(DEVICE_A, password(DEVICE_A), client_id=unique("silent-"),
                           keepalive=1, will=(STATUS, "offline"))
    try:
        assert rc == 0, f"CONNACK {rc}"
        # We never send PINGREQ. 1.5 x 1 s later the broker drops us.
        started = time.monotonic()
        backend.expect(STATUS, "offline", timeout=WAIT)
        assert time.monotonic() - started < 4
    finally:
        sock.close()


def test_offline_status_is_retained_for_late_subscribers(probe, clean_status):
    sock, rc = raw_connect(DEVICE_A, password(DEVICE_A), client_id=unique("silent-"),
                           keepalive=1, will=(STATUS, "offline"))
    sock.close()  # abrupt close, no DISCONNECT -> will published
    assert rc == 0
    time.sleep(0.5)

    late = probe(BACKEND)
    late.connect_ok()
    late.subscribe(STATUS)
    msg = late.expect(STATUS, "offline")
    assert msg.retain, "status must be a retained message"


def test_clean_disconnect_does_not_fire_will(backend, probe, clean_status):
    backend.subscribe(STATUS)
    dev = probe(DEVICE_A, will=(STATUS, "offline"))
    dev.connect_ok()
    dev.publish(STATUS, "online", retain=True)
    backend.expect(STATUS, "online")
    dev.close()  # proper DISCONNECT
    assert not backend.received_payload("offline")
