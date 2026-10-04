"""Shared fixtures for the broker integration tests.

The tests talk to a RUNNING broker (docker compose up -d) exactly like a real
client: TLS on MQTT_TLS_PORT, CA verification, real users from secrets/.
Run them with scripts/test.sh, which provisions the test users first.
"""

from __future__ import annotations

import os
import queue
import socket
import ssl
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

ROOT = Path(__file__).resolve().parents[1]

HOST = os.environ.get("MQTT_HOST", "localhost")
TLS_PORT = int(os.environ.get("MQTT_TLS_PORT", "8883"))
DEBUG_PORT = int(os.environ.get("MQTT_DEBUG_PORT", "1883"))
CAFILE = os.environ.get("MQTT_CAFILE", str(ROOT / "mosquitto/certs/ca.crt"))
SECRETS = Path(os.environ.get("SECRETS_DIR", str(ROOT / "secrets")))
PREFIX = os.environ.get("TOPIC_PREFIX", "dev")
BACKEND = os.environ.get("BACKEND_USER", "backend")

DEVICE_A = "test-dev-01"
DEVICE_B = "test-dev-02"

# How long to wait for something that SHOULD happen / to be sure something
# that should NOT happen really did not.
WAIT = 5.0
QUIET = 1.5


def topic(device: str, leaf: str) -> str:
    return f"{PREFIX}/{device}/{leaf}"


def password(user: str) -> str:
    path = SECRETS / f"{user}.pass"
    if not path.is_file():
        pytest.skip(f"{path} missing — run scripts/test.sh (it provisions test users)")
    return path.read_text().strip()


def unique(tag: str = "") -> str:
    return f"{tag}{uuid.uuid4().hex[:12]}"


def tls_context(check_hostname: bool = True) -> ssl.SSLContext:
    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=CAFILE)
    ctx.check_hostname = check_hostname
    return ctx


@dataclass
class Received:
    topic: str
    payload: bytes
    qos: int
    retain: bool


class Probe:
    """Small synchronous wrapper around a paho client for tests."""

    def __init__(self, user: str | None, pw: str | None, *, client_id: str | None = None,
                 clean_session: bool = True, tls: bool = True, port: int | None = None,
                 will: tuple[str, str] | None = None, keepalive: int = 30):
        self.client_id = client_id or unique("pytest-")
        self.port = port or (TLS_PORT if tls else DEBUG_PORT)
        self.messages: "queue.Queue[Received]" = queue.Queue()
        self.connack: "queue.Queue[tuple[mqtt.ReasonCode, bool]]" = queue.Queue()
        self.subacks: "queue.Queue[int]" = queue.Queue()
        # Everything ever received, including messages expect() skipped over.
        self.history: list[Received] = []
        self.keepalive = keepalive
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id,
                        clean_session=clean_session, protocol=mqtt.MQTTv311)
        if user is not None:
            c.username_pw_set(user, pw)
        if tls:
            c.tls_set_context(tls_context())
        if will:
            c.will_set(will[0], will[1], qos=1, retain=True)
        c.on_connect = lambda _c, _u, flags, rc, _p: self.connack.put((rc, flags.session_present))
        c.on_subscribe = lambda _c, _u, mid, _rcs, _p: self.subacks.put(mid)
        c.on_message = self._on_message
        self.client = c

    def _on_message(self, _c, _u, m) -> None:
        r = Received(m.topic, m.payload, m.qos, bool(m.retain))
        self.history.append(r)
        self.messages.put(r)

    # -- connection -------------------------------------------------------
    def connect(self) -> tuple[mqtt.ReasonCode, bool]:
        """Connect and return (reason_code, session_present)."""
        self.client.connect(HOST, self.port, keepalive=self.keepalive)
        self.client.loop_start()
        try:
            rc, present = self.connack.get(timeout=WAIT)
        except queue.Empty:
            self.close()
            raise AssertionError("no CONNACK received") from None
        if rc.is_failure:
            self.close()
        return rc, present

    def connect_ok(self) -> bool:
        rc, present = self.connect()
        assert not rc.is_failure, f"{self.client_id}: connection refused: {rc}"
        return present

    def close(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()

    # -- pub/sub ----------------------------------------------------------
    def subscribe(self, *topics: str, qos: int = 1) -> None:
        result, mid = self.client.subscribe([(t, qos) for t in topics])
        assert result == mqtt.MQTT_ERR_SUCCESS
        # Wait for the SUBACK so the subscription is active before we go on.
        assert self.subacks.get(timeout=WAIT) == mid

    def publish(self, t: str, payload: str | bytes, qos: int = 1, retain: bool = False) -> None:
        info = self.client.publish(t, payload, qos=qos, retain=retain)
        info.wait_for_publish(WAIT)  # QoS 1: returns after PUBACK

    def expect(self, t: str, payload: str | bytes | None = None,
               timeout: float = WAIT) -> Received:
        """Wait for a message on topic t (optionally with a given payload)."""
        want = payload.encode() if isinstance(payload, str) else payload
        while True:
            try:
                m = self.messages.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError(f"timed out waiting for {t!r} {want!r}") from None
            if m.topic == t and (want is None or m.payload == want):
                return m

    def received_payload(self, payload: str | bytes, quiet: float = QUIET) -> bool:
        """After waiting `quiet` s, was `payload` EVER received (on any topic)?"""
        self.drain(quiet)
        want = payload.encode() if isinstance(payload, str) else payload
        return any(m.payload == want for m in self.history)

    def drain(self, quiet: float = QUIET) -> list[Received]:
        """Collect everything that arrives until nothing comes for `quiet` s."""
        got = []
        while True:
            try:
                got.append(self.messages.get(timeout=quiet))
            except queue.Empty:
                return got


@pytest.fixture
def probe():
    """Factory: probe(user, ...) -> Probe; all are closed after the test."""
    made: list[Probe] = []

    def factory(user: str | None, pw: str | None = None, **kw) -> Probe:
        if user is not None and pw is None:
            pw = password(user)
        p = Probe(user, pw, **kw)
        made.append(p)
        return p

    yield factory
    for p in made:
        try:
            p.close()
        except Exception:
            pass


@pytest.fixture
def persistent_id(probe):
    """persistent_id(user) -> fresh client id; its persistent session is wiped
    (reconnect with clean_session=True) after the test."""
    used: list[tuple[str, str]] = []

    def factory(user: str) -> str:
        cid = unique("pytest-persist-")
        used.append((user, cid))
        return cid

    yield factory
    for user, cid in used:
        wipe = Probe(user, password(user), client_id=cid, clean_session=True)
        wipe.connect()
        wipe.close()


@pytest.fixture
def backend(probe) -> Probe:
    p = probe(BACKEND)
    p.connect_ok()
    return p


@pytest.fixture
def device_a(probe) -> Probe:
    p = probe(DEVICE_A)
    p.connect_ok()
    return p


# ---------------------------------------------------------------------------
# Minimal hand-written MQTT 3.1.1 CONNECT, for cases where we need control a
# normal client library does not give (e.g. go silent without closing TCP).
# ---------------------------------------------------------------------------
def _mqtt_str(s: str) -> bytes:
    b = s.encode()
    return struct.pack("!H", len(b)) + b


def _remaining_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def raw_connect(user: str, pw: str, *, client_id: str, keepalive: int,
                will: tuple[str, str] | None = None) -> tuple[ssl.SSLSocket, int]:
    """Open a TLS socket, send CONNECT, return (socket, CONNACK return code)."""
    flags = 0x80 | 0x40 | 0x02  # username, password, clean session
    payload = _mqtt_str(client_id)
    if will:
        flags |= 0x04 | 0x08 | 0x20  # will flag, will QoS 1, will retain
        payload += _mqtt_str(will[0]) + _mqtt_str(will[1])
    payload += _mqtt_str(user) + _mqtt_str(pw)
    var_header = _mqtt_str("MQTT") + bytes([4, flags]) + struct.pack("!H", keepalive)
    body = var_header + payload
    packet = bytes([0x10]) + _remaining_length(len(body)) + body

    sock = tls_context().wrap_socket(socket.create_connection((HOST, TLS_PORT), timeout=WAIT),
                                     server_hostname=HOST)
    sock.sendall(packet)
    connack = b""
    while len(connack) < 4:
        chunk = sock.recv(4 - len(connack))
        if not chunk:
            break
        connack += chunk
    rc = connack[3] if len(connack) == 4 and connack[0] == 0x20 else -1
    return sock, rc
