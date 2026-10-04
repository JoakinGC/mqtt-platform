#!/usr/bin/env python3
"""Simulate N MQTT devices against the mqtt-platform broker.

Each simulated device:
  * authenticates as its own user (``sim-001``, ``sim-002``, ...), password
    read from ``secrets/<user>.pass`` (create them with
    ``scripts/provision-simulator.sh N``);
  * connects over TLS, verifying the broker certificate against our CA;
  * registers a Last Will: ``<prefix>/<id>/status`` = ``offline`` (retained);
  * publishes ``online`` (retained) on connect;
  * publishes JSON telemetry on ``<prefix>/<id>/telemetry`` every interval;
  * listens for commands on ``<prefix>/<id>/cmd``.

Every option can also be set via environment variables (see --help).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import signal
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

log = logging.getLogger("simulator")


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Device:
    device_id: str
    password: str
    prefix: str
    qos: int
    client: mqtt.Client = field(init=False)
    seq: int = 0
    started: float = field(default_factory=time.monotonic)
    # Simple random walks so the data looks plausible on a dashboard.
    temperature: float = field(default_factory=lambda: random.uniform(19, 24))
    humidity: float = field(default_factory=lambda: random.uniform(40, 60))
    battery: float = field(default_factory=lambda: random.uniform(3.7, 4.2))

    def topic(self, leaf: str) -> str:
        return f"{self.prefix}/{self.device_id}/{leaf}"

    def telemetry(self) -> dict:
        self.seq += 1
        self.temperature += random.uniform(-0.3, 0.3)
        self.humidity = min(100, max(0, self.humidity + random.uniform(-1, 1)))
        self.battery = max(3.3, self.battery - random.uniform(0, 0.002))
        return {
            "device_id": self.device_id,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seq": self.seq,
            "temperature_c": round(self.temperature, 2),
            "humidity_pct": round(self.humidity, 1),
            "battery_v": round(self.battery, 3),
            "rssi_dbm": random.randint(-85, -45),
            "uptime_s": int(time.monotonic() - self.started),
        }


def build_client(dev: Device, args: argparse.Namespace) -> mqtt.Client:
    # clean_session=False: the broker keeps the device's cmd subscription and
    # queues QoS 1 commands while the device is offline.
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=dev.device_id,
        clean_session=False,
        protocol=mqtt.MQTTv311,
    )
    client.username_pw_set(dev.device_id, dev.password)
    if args.tls:
        # Verifies the server cert chain AND that its SAN matches args.host.
        client.tls_set(ca_certs=args.cafile, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.will_set(dev.topic("status"), "offline", qos=1, retain=True)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(c, _userdata, _flags, reason_code, _props):
        if reason_code.is_failure:
            log.error("%s: connection refused: %s", dev.device_id, reason_code)
            return
        log.info("%s: connected", dev.device_id)
        c.publish(dev.topic("status"), "online", qos=1, retain=True)
        c.subscribe(dev.topic("cmd"), qos=1)

    def on_disconnect(_c, _userdata, _flags, reason_code, _props):
        if reason_code != 0:
            log.warning("%s: disconnected (%s), retrying...", dev.device_id, reason_code)

    def on_message(_c, _userdata, msg):
        log.info("%s: CMD on %s: %s", dev.device_id, msg.topic,
                 msg.payload.decode(errors="replace"))

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    root = Path(__file__).resolve().parents[2]
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", "--count", type=int, default=int(env("SIM_COUNT", "3")),
                   help="number of devices (env SIM_COUNT, default 3)")
    p.add_argument("-i", "--interval", type=float, default=float(env("SIM_INTERVAL", "5")),
                   help="seconds between telemetry messages (env SIM_INTERVAL, default 5)")
    p.add_argument("--duration", type=float, default=float(env("SIM_DURATION", "0")),
                   help="stop after N seconds, 0 = run until Ctrl+C (env SIM_DURATION)")
    p.add_argument("--host", default=env("MQTT_HOST", "localhost"),
                   help="broker host; must match a certificate SAN (env MQTT_HOST)")
    p.add_argument("--port", type=int, default=int(env("MQTT_TLS_PORT", "8883")),
                   help="broker TLS port (env MQTT_TLS_PORT)")
    p.add_argument("--cafile", default=env("MQTT_CAFILE", str(root / "mosquitto/certs/ca.crt")),
                   help="CA certificate (env MQTT_CAFILE)")
    p.add_argument("--no-tls", dest="tls", action="store_false",
                   help="plain MQTT (only for the 127.0.0.1:1883 debug listener)")
    p.add_argument("--prefix", default=env("TOPIC_PREFIX", "dev"),
                   help="topic prefix (env TOPIC_PREFIX)")
    p.add_argument("--user-prefix", default=env("SIM_USER_PREFIX", "sim-"),
                   help="device id prefix (env SIM_USER_PREFIX, default sim-)")
    p.add_argument("--secrets-dir", default=env("SECRETS_DIR", str(root / "secrets")),
                   help="directory with <user>.pass files (env SECRETS_DIR)")
    p.add_argument("--qos", type=int, choices=(0, 1), default=1)
    p.add_argument("--keepalive", type=int, default=30,
                   help="seconds; broker allows 1..300")
    p.add_argument("-v", "--verbose", action="store_true", help="log every message")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s")
    if args.count < 1:
        log.error("--count must be >= 1")
        return 2

    devices: list[Device] = []
    for i in range(1, args.count + 1):
        dev_id = f"{args.user_prefix}{i:03d}"
        pw_file = Path(args.secrets_dir) / f"{dev_id}.pass"
        if not pw_file.is_file():
            log.error("missing %s — run: scripts/provision-simulator.sh %d", pw_file, args.count)
            return 1
        devices.append(Device(dev_id, pw_file.read_text().strip(), args.prefix, args.qos))

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    for dev in devices:
        dev.client = build_client(dev, args)
        dev.client.connect_async(args.host, args.port, keepalive=args.keepalive)
        dev.client.loop_start()

    log.info("simulating %d device(s) -> %s:%d (tls=%s), every %.1fs. Ctrl+C to stop.",
             len(devices), args.host, args.port, args.tls, args.interval)
    # Give the initial connections a moment so the first round is not skipped.
    connect_by = time.monotonic() + 10
    while not stop.is_set() and time.monotonic() < connect_by \
            and not all(d.client.is_connected() for d in devices):
        stop.wait(0.1)

    deadline = time.monotonic() + args.duration if args.duration > 0 else None
    sent = 0
    while not stop.is_set() and (deadline is None or time.monotonic() < deadline):
        for dev in devices:
            if not dev.client.is_connected():
                continue
            payload = json.dumps(dev.telemetry(), separators=(",", ":"))
            dev.client.publish(dev.topic("telemetry"), payload, qos=args.qos)
            sent += 1
            log.debug("%s -> %s", dev.topic("telemetry"), payload)
        stop.wait(args.interval)

    # Clean shutdown: a normal DISCONNECT does NOT trigger the Last Will, so
    # publish "offline" ourselves first.
    log.info("stopping (%d telemetry messages sent)...", sent)
    for dev in devices:
        if dev.client.is_connected():
            dev.client.publish(dev.topic("status"), "offline", qos=1, retain=True).wait_for_publish(2)
        dev.client.disconnect()
        dev.client.loop_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
