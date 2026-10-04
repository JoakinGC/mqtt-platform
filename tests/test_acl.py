"""ACL: devices are confined to their own topics; backend sees all, commands all.

Note: with MQTT 3.1.1, Mosquitto 2.0 does not tell a client that a publish
or subscription was denied (PUBACK / SUBACK look normal). Denial shows up as
"the message is never delivered", so that is what these tests check. Each
test sends a forbidden message followed by an allowed "marker" on the same
connection: once the marker arrives, the forbidden one would have arrived
before it (in-order delivery) if the ACL let it through.
"""

from conftest import DEVICE_A, DEVICE_B, PREFIX, topic, unique


def test_device_cannot_publish_to_another_devices_topics(backend, device_a):
    backend.subscribe(f"{PREFIX}/#")
    forbidden = unique("forbidden-")
    marker = unique("marker-")

    for leaf in ("telemetry", "status", "cmd"):
        device_a.publish(topic(DEVICE_B, leaf), forbidden)
    device_a.publish(topic(DEVICE_A, "telemetry"), marker)

    backend.expect(topic(DEVICE_A, "telemetry"), marker)
    assert not backend.received_payload(forbidden), "ACL leak: foreign topic accepted"


def test_device_cannot_publish_commands_even_to_itself(backend, device_a):
    backend.subscribe(topic(DEVICE_A, "#"))
    forbidden, marker = unique("forbidden-"), unique("marker-")
    device_a.publish(topic(DEVICE_A, "cmd"), forbidden)
    device_a.publish(topic(DEVICE_A, "telemetry"), marker)
    backend.expect(topic(DEVICE_A, "telemetry"), marker)
    assert not backend.received_payload(forbidden)


def test_device_cannot_read_another_devices_commands(backend, device_a):
    # Try both the explicit topic and a wildcard over the whole tree.
    device_a.subscribe(topic(DEVICE_B, "cmd"), f"{PREFIX}/#")
    secret, marker = unique("for-b-"), unique("for-a-")
    backend.publish(topic(DEVICE_B, "cmd"), secret)
    backend.publish(topic(DEVICE_A, "cmd"), marker)

    device_a.expect(topic(DEVICE_A, "cmd"), marker)
    assert not device_a.received_payload(secret), "device A read device B's command"


def test_device_cannot_read_other_devices_telemetry(probe, device_a):
    device_b = probe(DEVICE_B)
    device_b.connect_ok()
    device_a.subscribe(topic(DEVICE_B, "telemetry"))
    data = unique("b-data-")
    device_b.publish(topic(DEVICE_B, "telemetry"), data)
    assert not device_a.received_payload(data)


def test_backend_reads_everything_and_commands_devices(backend, device_a):
    backend.subscribe(f"{PREFIX}/#")
    device_a.subscribe(topic(DEVICE_A, "cmd"))

    data = unique("telemetry-")
    device_a.publish(topic(DEVICE_A, "telemetry"), data)
    backend.expect(topic(DEVICE_A, "telemetry"), data)

    cmd = unique("reboot-")
    backend.publish(topic(DEVICE_A, "cmd"), cmd)
    device_a.expect(topic(DEVICE_A, "cmd"), cmd)


def test_backend_cannot_impersonate_a_device(backend, probe):
    watcher = probe(DEVICE_A)
    watcher.connect_ok()
    backend.subscribe(topic(DEVICE_A, "#"))
    forbidden, marker = unique("fake-"), unique("marker-")
    backend.publish(topic(DEVICE_A, "telemetry"), forbidden)
    backend.publish(topic(DEVICE_A, "cmd"), marker)
    backend.expect(topic(DEVICE_A, "cmd"), marker)
    assert not backend.received_payload(forbidden)
