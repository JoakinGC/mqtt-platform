# mqtt-platform

A minimal, secure-by-default **MQTT broker for an IoT project**, running
[Eclipse Mosquitto 2](https://mosquitto.org/) in Docker on a Raspberry Pi
(or any Linux box) inside a local network.

- 🔒 No anonymous access, one account per device, per-device topic ACLs
- 🔐 TLS (private CA, server certificate) on the LAN; plain-text only on `127.0.0.1`
- 💀 Last Will + retained `online`/`offline` status per device
- 📦 QoS 1 with persistent sessions: nothing is lost while a client is offline
- 🧪 28 integration tests (auth, ACL, Last Will, QoS 1, TLS) + a device simulator
- 🐳 Only Docker is required on the host; images pinned by version **and** digest, multi-arch (amd64 / arm64)

> **Scope:** LAN only. Nothing here is meant to be exposed to the internet and
> no router configuration is needed (or wanted).

---

## Contents

1. [Architecture](#architecture)
2. [Security model](#security-model)
3. [Repository layout](#repository-layout)
4. [Quick start](#quick-start)
5. [Configuration (`.env`)](#configuration-env)
6. [Certificates (PKI)](#certificates-pki)
7. [Users](#users)
8. [Connecting a real device](#connecting-a-real-device)
9. [Simulator](#simulator)
10. [Tests](#tests)
11. [Operations](#operations)
12. [Moving to the Raspberry Pi](#moving-to-the-raspberry-pi)
13. [Troubleshooting](#troubleshooting)
14. [Next steps](#next-steps)

---

## Architecture

```mermaid
flowchart LR
  subgraph LAN["Local network"]
    D1["Device sim-001<br/>(microcontroller)"]
    D2["Device sim-002"]
    subgraph HOST["Raspberry Pi — Docker"]
      direction TB
      M["Mosquitto 2.0.22<br/>auth + ACL + persistence"]
      L1["listener 8883<br/>TLS ≥ 1.2"]
      L2["listener 1883<br/>plain, 127.0.0.1 only"]
      L1 --- M
      L2 --- M
      V[("volumes<br/>data/ log/")]
      M --- V
    end
    B["Backend<br/>(user: backend)"]
  end
  D1 -- "MQTT/TLS :8883" --> L1
  D2 -- "MQTT/TLS :8883" --> L1
  B -- "MQTT/TLS :8883" --> L1
  DBG["mosquitto_sub / tests<br/>on the host"] -. "debug :1883" .-> L2
```

### Topic scheme

The prefix is configurable (`TOPIC_PREFIX`, default `dev`). The device id is the MQTT username.

| Topic | Direction | QoS | Retained | Payload |
|---|---|---|---|---|
| `dev/{id}/telemetry` | device → backend | 1 | no | JSON, e.g. `{"device_id":"sim-001","ts":"2026-10-04T09:45:32+00:00","seq":1,"temperature_c":21.3,"humidity_pct":53.2,"battery_v":3.95,"rssi_dbm":-78,"uptime_s":2}` |
| `dev/{id}/status` | device → backend | 1 | **yes** | `online` on connect; `offline` as **Last Will** (and on clean shutdown) |
| `dev/{id}/cmd` | backend → device | 1 | no | free-form command (application-defined) |

### Access control

| User | Publish (write) | Subscribe (read) |
|---|---|---|
| device `{id}` | `dev/{id}/telemetry`, `dev/{id}/status` | `dev/{id}/cmd` |
| `backend` | `dev/+/cmd` | `dev/#` |
| anyone else / anonymous | — (connection refused) | — |

Source: [`mosquitto/config/acl.template`](mosquitto/config/acl.template) →
rendered to `mosquitto/config/acl` by `scripts/render-acl.sh`.

> With MQTT 3.1.1, Mosquitto 2.0 does **not** report ACL denials to the
> client: PUBACK/SUBACK look normal, the message is just never delivered.
> Keep that in mind when debugging a device that "publishes fine" but whose
> data never shows up — check its username and topic.

---

## Security model

| Threat | Mitigation |
|---|---|
| Unknown client connects | `allow_anonymous false`; per-device users with 144-bit random passwords, hashed with PBKDF2-SHA512 |
| Compromised device reads/forges other devices' data or sends commands | ACL per username (`%u`); device ids validated (`[A-Za-z0-9_-]`, no MQTT wildcards) |
| Eavesdropping / MITM on the LAN | TLS ≥ 1.2 on 8883, server cert signed by a private CA, SANs for every name/IP used |
| Plain-text listener abused from the LAN | 1883 is published on `127.0.0.1` only (tested) |
| CA key theft | CA key AES-256-encrypted with a passphrase, mode 600, **never mounted in a container**, git-ignored |
| Secrets in git | `.gitignore` covers `.env`, keys, certs, `passwd`, `secrets/`; passwords never passed on the command line |
| Dead devices look alive | `max_keepalive 300` (keepalive 0 or > 300 refused) → Last Will always fires |
| Resource exhaustion | connection, packet size, in-flight and queue limits; container memory/pid limits |
| Container breakout impact | runs as the host user (not root), read-only rootfs, all capabilities dropped, `no-new-privileges` |

**Out of scope for the MVP:** brute-force rate limiting (Mosquitto has none;
see fail2ban in [Next steps](#next-steps)), certificate revocation (CRL),
internet exposure.

> ⚠️ **Docker and host firewalls.** Ports published by Docker are
> handled in Docker's own iptables chains and **bypass `ufw` rules**. Do not
> rely on `ufw deny 8883` to hide the broker; instead set `MQTT_TLS_BIND` in
> `.env` to the LAN IP you want to listen on. This project does not touch
> the host firewall.

---

## Repository layout

```
mqtt-platform/
├── docker-compose.yml          # broker (+ "tools" profile for simulator/tests)
├── .env.example                # copy to .env (git-ignored)
├── mosquitto/
│   ├── config/
│   │   ├── mosquitto.conf      # listeners, auth, limits, persistence, logs
│   │   ├── acl.template        # ACL source (edit this)
│   │   ├── acl                 # rendered ACL (scripts/render-acl.sh)
│   │   └── passwd              # hashed passwords      (git-ignored)
│   ├── certs/                  # server.crt/.key, ca.crt (git-ignored)
│   ├── data/                   # persistence DB         (git-ignored)
│   └── log/                    # mosquitto.log          (git-ignored)
├── pki/
│   ├── gen-ca.sh               # private CA (once)
│   ├── gen-server-cert.sh      # issue + install broker certificate
│   ├── renew-server-cert.sh    # one-shot: re-issue + restart + verify
│   ├── gen-device-cert.sh      # per-device client certs (prepared, NOT active)
│   └── ca/                     # ca.key (encrypted) + ca.crt (git-ignored)
├── scripts/
│   ├── init.sh                 # first-time setup
│   ├── add-user.sh / remove-user.sh / list-users.sh
│   ├── render-acl.sh
│   ├── provision-simulator.sh  # sim-001..N users
│   ├── simulate.sh             # run the simulator (container)
│   └── test.sh                 # run the test-suite (container)
├── secrets/                    # *.pass for simulator/tests (git-ignored)
├── tools/
│   ├── Dockerfile              # pinned Python image for simulator + tests
│   └── simulator/simulator.py
└── tests/                      # pytest integration tests
```

---

## Quick start

Requirements: Docker Engine with Compose v2, `bash`, `openssl`, `git`.
Tested on Ubuntu 22.04 x86_64; target: Raspberry Pi OS 64-bit (arm64).

```bash
git clone <your-repo-url> mqtt-platform && cd mqtt-platform

# 1. Create .env (uid/gid + detected LAN IP), dirs, empty passwd, ACL
scripts/init.sh
nano .env                      # review SERVER_IPS / SERVER_DNS_NAMES

# 2. PKI: private CA (asks for a NEW passphrase) + server certificate
pki/gen-ca.sh
pki/gen-server-cert.sh         # asks for the CA passphrase

# 3. Start the broker
docker compose up -d
docker compose ps              # STATUS should become "healthy"

# 4. Users
scripts/add-user.sh backend --save          # backend (password -> secrets/)
scripts/add-user.sh kitchen-sensor          # a real device (password shown once)

# 5. Try it
scripts/provision-simulator.sh 3
scripts/simulate.sh --count 3 --interval 2  # Ctrl+C to stop
scripts/test.sh                             # 28 tests
```

Watch the traffic as the backend (on the host, via the local debug listener):

```bash
docker exec -i mqtt-broker sh -c \
  'mosquitto_sub -p 1883 -u backend -P "$(cat)" -t "dev/#" -v' < secrets/backend.pass
```

(The password is fed through stdin so it does not end up in your shell history.)

---

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `MOSQUITTO_IMAGE` | `eclipse-mosquitto:2.0.22@sha256:199e…` | broker image, pinned by tag + multi-arch digest |
| `PYTHON_IMAGE` | `python:3.12.15-slim-bookworm@sha256:54c8…` | base of the tools image |
| `PUID` / `PGID` | your `id -u` / `id -g` | containers run as this user |
| `MQTT_TLS_BIND` | `0.0.0.0` | host address for the TLS listener (set a LAN IP to restrict) |
| `MQTT_TLS_PORT` | `8883` | TLS port |
| `MQTT_DEBUG_PORT` | `1883` | plain port, always bound to `127.0.0.1` |
| `TOPIC_PREFIX` | `dev` | first topic level; run `scripts/render-acl.sh` after changing |
| `BACKEND_USER` | `backend` | user with fleet-wide access |
| `SERVER_DNS_NAMES` | `localhost <hostname>.local` | DNS SANs of the server cert |
| `SERVER_IPS` | `127.0.0.1 <LAN IP>` | IP SANs of the server cert |
| `CA_DAYS` / `SERVER_DAYS` / `DEVICE_DAYS` | 3650 / 825 / 825 | validity |
| `CA_KEY_BITS` / `SERVER_KEY_BITS` | 3072 / 2048 | RSA sizes (RSA = widest MCU TLS support) |
| `MQTT_HOST` | `localhost` | host the simulator/tests connect to (must be a SAN) |

### Broker limits

| Setting | Value | Why |
|---|---|---|
| `max_connections` | 100 (TLS), 10 (debug) | caps sockets/memory on a Pi; plenty for a small fleet |
| `max_packet_size` | 64 KiB | telemetry is ~200 B; rejects oversized/malicious packets |
| `max_inflight_messages` | 20 | un-acked QoS 1 messages per client |
| `max_queued_messages` / `max_queued_bytes` | 1000 / 10 MiB | per offline client; bounded memory |
| `max_keepalive` | 300 s | forces liveness detection; keepalive 0 or > 300 is refused |
| `persistent_client_expiration` | 7 days | abandoned sessions are purged |

---

## Certificates (PKI)

All files are created with mode 600/700 and are git-ignored.

### 1. Private CA (once per installation)

```bash
pki/gen-ca.sh
```

- Creates `pki/ca/ca.key` (RSA-3072, **AES-256 encrypted**) and `pki/ca/ca.crt`
  (10 years, `CA:TRUE, pathlen:0`).
- You choose the passphrase interactively.
  **Store it in a password manager** (Bitwarden, KeePassXC, 1Password…).
  Without it you cannot issue or renew any certificate; whoever has the key
  *and* the passphrase can impersonate your broker.
- The CA key is **never** mounted into a container. Back up `pki/ca/`
  somewhere offline (encrypted USB, password-manager attachment).
- `ca.crt` is public: it is what devices use to verify the broker.

### 2. Server certificate

```bash
pki/gen-server-cert.sh
```

Issues a new key + certificate with the SANs from `.env`
(`SERVER_DNS_NAMES`, `SERVER_IPS`), `extendedKeyUsage=serverAuth`, a random
128-bit serial, and installs `server.crt`, `server.key` and `ca.crt` into
`mosquitto/certs/`.

### 3. Re-issue after an IP / hostname change (one command)

When you learn the Pi's IP (or it changes because of DHCP), add it to
`SERVER_IPS` in `.env` and run:

```bash
pki/renew-server-cert.sh
```

It re-issues the server certificate, restarts the broker and prints the
certificate actually served on 8883. **The CA is not touched**, so devices
keep working without any change.

> **Tip — the IP can't be fixed in the router?** Clients can use the Pi's
> mDNS name (`<hostname>.local`, served by avahi on Raspberry Pi OS), which is
> already a SAN by default. Note that many microcontroller stacks do not resolve
> `.local` names out of the box; for those, add every IP the Pi may get, or
> reserve the address on the router later.

Inspect / check expiry:

```bash
openssl x509 -in mosquitto/certs/server.crt -noout -subject -enddate -ext subjectAltName
openssl s_client -connect localhost:8883 -CAfile mosquitto/certs/ca.crt -verify_return_error </dev/null
```

### 4. Per-device certificates (prepared, not active)

```bash
pki/gen-device-cert.sh kitchen-sensor   # -> pki/out/devices/kitchen-sensor/
```

Issues a client certificate (`CN=<device-id>`, `extendedKeyUsage=clientAuth`).
The broker ignores it until you enable mutual TLS: uncomment
`require_certificate true` and `use_identity_as_username true` in
`mosquitto.conf` and restart. See [Next steps](#next-steps).

---

## Users

```bash
scripts/add-user.sh <device-id>                 # random password, printed ONCE
scripts/add-user.sh <device-id> --save          # random password -> secrets/<id>.pass
echo -n 'my-long-password' | scripts/add-user.sh <device-id> --password-stdin
scripts/add-user.sh <existing-user>             # = rotate its password
scripts/remove-user.sh <device-id>
scripts/list-users.sh
```

- The username **is** the device id and becomes part of its topics.
  Allowed characters: `A-Z a-z 0-9 _ -` (max 64).
- Passwords are hashed by `mosquitto_passwd` from the pinned broker image
  (PBKDF2-SHA512). They are fed through stdin, never through argv.
- The broker reloads `passwd` and `acl` on the fly (SIGHUP) — no downtime.
  A removed user's *existing* connection stays up until it reconnects;
  `docker compose restart mosquitto` kicks it immediately.
- `secrets/` is meant for the simulator, tests and local development. For
  real devices, keep the password in your password manager and in the device
  configuration only.

---

## Connecting a real device

Checklist for the firmware developer:

| Parameter | Value |
|---|---|
| Host | broker IP or DNS name — **must be one of the certificate SANs** |
| Port | `8883` (TLS) |
| TLS | TLS 1.2 or 1.3; verify the server with `ca.crt` (RSA-2048 server key, SHA-256 signature) |
| Username / password | from `scripts/add-user.sh <device-id>` |
| Client id | any unique string; the device id is the natural choice |
| Keepalive | **1 – 300 s** (e.g. 60). 0 or > 300 → refused with CONNACK 2 "identifier rejected" |
| Clean session | `false` if the device must receive commands sent while it was offline |
| Last Will | topic `dev/<id>/status`, payload `offline`, QoS 1, **retain** |
| On connect | publish `online` to `dev/<id>/status` (QoS 1, retain); subscribe `dev/<id>/cmd` (QoS 1) |
| Telemetry | `dev/<id>/telemetry`, QoS 1, JSON, < 64 KiB |
| Clock | certificate validity is checked against the device clock: sync time (SNTP) before connecting, or the TLS library may reject the certificate |

Smoke test from a laptop on the LAN (`mosquitto-clients` installed):

```bash
mosquitto_sub -h <pi-ip> -p 8883 --cafile ca.crt -u <device-id> -P '<password>' \
  -t 'dev/<device-id>/cmd' -d
```

---

## Simulator

`tools/simulator/simulator.py` (paho-mqtt 2.1) simulates N devices
(`sim-001`, `sim-002`, …), each with its own credentials, TLS, Last Will,
retained status, a persistent session for commands, and JSON telemetry.

```bash
scripts/provision-simulator.sh 5            # users sim-001..005, passwords in secrets/
scripts/simulate.sh -n 5 -i 2               # 5 devices, every 2 s, until Ctrl+C
scripts/simulate.sh -n 5 --duration 60      # stop after 60 s
scripts/simulate.sh --host 192.168.1.50     # connect via LAN IP (must be a SAN)
scripts/simulate.sh --help
```

Send a command to a simulated device (it is logged by the simulator):

```bash
docker exec -i mqtt-broker sh -c \
  'mosquitto_pub -p 1883 -u backend -P "$(cat)" -t dev/sim-001/cmd -q 1 -m "set_interval 10"' \
  < secrets/backend.pass
```

On Ctrl+C the simulator publishes `offline` itself (a clean DISCONNECT does
not trigger the Last Will). Kill it with `docker kill` to see the will fire.

Without Docker, in a virtualenv: `pip install -r tools/simulator/requirements.txt`
and `python tools/simulator/simulator.py --help`.

---

## Tests

```bash
docker compose up -d
scripts/add-user.sh backend --save      # once (tests need the backend password)
scripts/test.sh                         # all
scripts/test.sh -k last_will -v         # subset, verbose
```

`scripts/test.sh` creates `test-dev-01` / `test-dev-02`, runs pytest in the
tools container against the **running** broker, and removes the test users
afterwards (`KEEP_TEST_USERS=1` to keep them).

| File | What it proves |
|---|---|
| `test_auth.py` | anonymous, wrong password and unknown users are refused on **both** listeners; keepalive 0 / 301 refused |
| `test_acl.py` | a device cannot publish to or read another device's topics, cannot send commands; backend reads everything, commands devices, cannot impersonate a device |
| `test_last_will.py` | `offline` is published when the device process is killed (TCP closed, no DISCONNECT) and when it silently stops (keepalive timeout); it is retained; it is **not** sent on a clean disconnect |
| `test_qos1_persistence.py` | QoS 1 messages published while the subscriber is offline are delivered, in order, after it reconnects (backend ← telemetry and device ← cmd); QoS 0 ones are not |
| `test_tls_and_listeners.py` | cert verifies against our CA; wrong hostname / unknown CA rejected; TLS 1.1 refused by the server; 1883 unreachable and 8883 reachable on the LAN IP |

ACL tests are "negative" (a message must *not* arrive). To make sure they
can fail, each one sends an allowed marker after the forbidden message and
inspects **every** message received. This was verified by temporarily adding
`pattern readwrite dev/#` to the ACL and enabling anonymous access: all
isolation tests failed as expected.

---

## Operations

```bash
docker compose logs -f mosquitto            # live log (also in mosquitto/log/)
docker compose kill -s SIGHUP mosquitto     # reload passwd + acl
docker compose restart mosquitto            # after editing mosquitto.conf / certs
docker compose down                         # stop (data in mosquitto/data/ is kept)
```

**Backup:** `pki/ca/` (+ the passphrase in your password manager),
`mosquitto/config/passwd`, `.env`. `mosquitto/data/` only holds retained
messages and sessions.

---

## Moving to the Raspberry Pi

The same images exist for arm64, so the steps are the [Quick start](#quick-start).
Recommendations:

1. **Create a new CA on the Pi** (`pki/gen-ca.sh`). Any CA created on a
   development machine is disposable; secrets never travel through git.
2. Put the Pi's IP(s) and hostname in `SERVER_IPS` / `SERVER_DNS_NAMES`
   (keep the dev PC's IP too if you still test from there), then
   `pki/gen-server-cert.sh`.
3. `docker compose up -d`, create users, run `scripts/test.sh`.
4. Give the firmware developer `mosquitto/certs/ca.crt` plus each device's
   credentials.

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| CONNACK 5 "not authorised" | wrong username/password, or user not created (`scripts/list-users.sh`) |
| CONNACK 2 "identifier rejected" | keepalive is 0 or > 300 |
| TLS `certificate verify failed` / hostname mismatch | the host you connect to is not a SAN → add it to `.env` and run `pki/renew-server-cert.sh`; or the device clock is wrong |
| Publishes succeed but nothing arrives | ACL denial (silent with MQTT 3.1.1): check username vs. topic |
| `Unable to open pwfile` at start | run `scripts/init.sh` |
| `fork/exec ~/.docker/cli-plugins/docker-buildx: no such file` | stale symlinks left by an old Docker Desktop install; the scripts avoid `compose build`, but you can remove the broken links from `~/.docker/cli-plugins/` |
| Permission denied on config/certs | `PUID`/`PGID` in `.env` must match the owner of the files |

---

## Next steps

- **Bridge to an edge/cloud broker** — a Mosquitto `connection` block that
  forwards `dev/+/telemetry` *out* and `dev/+/cmd` *in*, over TLS with its own
  credentials, so the LAN broker keeps working when the uplink is down
  (`cleansession false` + local queueing).
- **Per-device certificates (mTLS)** — enable the prepared block in
  `mosquitto.conf`, issue certificates with `pki/gen-device-cert.sh`, then
  disable passwords for devices. Add a CRL (`crlfile`) for revocation.
- **Ingestion into PostgreSQL** — a small service authenticated as `backend`
  subscribing to `dev/+/telemetry` and `dev/+/status` (persistent session,
  QoS 1) and writing to PostgreSQL (TimescaleDB for time-series); add a
  shared-subscription (`$share/ingest/...`) for horizontal scaling.
- **Hardening** — fail2ban on the Mosquitto log against password guessing
  (keep SSH allowed!), Prometheus metrics via `$SYS`, automated
  certificate-expiry alerts, regular password rotation.
