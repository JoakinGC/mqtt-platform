"""QoS 1 + persistent sessions: messages sent while a client is offline are
delivered when it reconnects with the same client id and clean_session=False."""

from conftest import BACKEND, DEVICE_A, topic, unique


def test_backend_receives_telemetry_published_while_it_was_offline(
        probe, device_a, persistent_id):
    t = topic(DEVICE_A, "telemetry")
    cid = persistent_id(BACKEND)

    sub = probe(BACKEND, client_id=cid, clean_session=False)
    sub.connect_ok()
    sub.subscribe(t, qos=1)
    sub.close()  # backend goes away; broker keeps its session

    sent = [unique(f"m{i}-") for i in range(3)]
    for payload in sent:
        device_a.publish(t, payload, qos=1)  # returns after the broker PUBACKs

    again = probe(BACKEND, client_id=cid, clean_session=False)
    assert again.connect_ok() is True, "broker should report session_present"
    got = [again.expect(t, p) for p in sent]
    assert [m.payload.decode() for m in got] == sent  # all of them, in order
    assert all(m.qos == 1 for m in got)


def test_device_receives_command_sent_while_it_was_offline(probe, backend, persistent_id):
    t = topic(DEVICE_A, "cmd")
    cid = persistent_id(DEVICE_A)

    dev = probe(DEVICE_A, client_id=cid, clean_session=False)
    dev.connect_ok()
    dev.subscribe(t, qos=1)
    dev.close()

    cmd = unique("set-interval-")
    backend.publish(t, cmd, qos=1)

    dev = probe(DEVICE_A, client_id=cid, clean_session=False)
    assert dev.connect_ok() is True, "broker should report session_present"
    assert dev.expect(t, cmd).qos == 1


def test_qos0_is_not_queued_for_offline_clients(probe, device_a, persistent_id):
    """Contrast case: QoS 0 messages are dropped for offline subscribers."""
    t, marker_t = topic(DEVICE_A, "telemetry"), topic(DEVICE_A, "status")
    cid = persistent_id(BACKEND)

    sub = probe(BACKEND, client_id=cid, clean_session=False)
    sub.connect_ok()
    sub.subscribe(t, qos=0)
    sub.subscribe(marker_t, qos=1)  # marker travels on a QoS 1 subscription
    sub.close()

    lost, marker = unique("qos0-"), unique("marker-")
    device_a.publish(t, lost, qos=0)
    device_a.publish(marker_t, marker, qos=1)

    again = probe(BACKEND, client_id=cid, clean_session=False)
    again.connect_ok()
    again.expect(marker_t, marker)
    assert not again.received_payload(lost)
