"""TLS listener checks and exposure of the plain-text debug listener."""

import os
import socket
import ssl

import pytest

from conftest import CAFILE, DEBUG_PORT, HOST, TLS_PORT, WAIT, tls_context


def test_server_certificate_verifies_against_our_ca():
    with socket.create_connection((HOST, TLS_PORT), timeout=WAIT) as raw:
        with tls_context().wrap_socket(raw, server_hostname=HOST) as tls:
            assert tls.version() in ("TLSv1.2", "TLSv1.3")
            assert tls.getpeercert()["subject"]


def test_hostname_not_in_san_is_rejected():
    with socket.create_connection((HOST, TLS_PORT), timeout=WAIT) as raw:
        with pytest.raises(ssl.SSLCertVerificationError):
            tls_context().wrap_socket(raw, server_hostname="not-in-the-san.invalid")


def test_unknown_ca_is_rejected():
    ctx = ssl.create_default_context()  # system CAs only, not ours
    with socket.create_connection((HOST, TLS_PORT), timeout=WAIT) as raw:
        with pytest.raises(ssl.SSLCertVerificationError):
            ctx.wrap_socket(raw, server_hostname=HOST)


@pytest.mark.filterwarnings("ignore:ssl.TLSVersion.TLSv1_1 is deprecated")
def test_tls_1_1_is_refused_by_the_server():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(CAFILE)
    # Allow old protocols on the client side (OpenSSL security level 0) so the
    # failure can only come from the broker's `tls_version tlsv1.2`.
    ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    ctx.minimum_version = ssl.TLSVersion.TLSv1_1
    ctx.maximum_version = ssl.TLSVersion.TLSv1_1
    with socket.create_connection((HOST, TLS_PORT), timeout=WAIT) as raw:
        # An ALERT *received* from the broker proves the server refused it.
        with pytest.raises(ssl.SSLError, match="TLSV1_ALERT_PROTOCOL_VERSION"):
            ctx.wrap_socket(raw, server_hostname=HOST)


def _is_local(ip: str) -> bool:
    """bind() only succeeds for addresses assigned to this host."""
    try:
        with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET) as s:
            s.bind((ip, 0))
        return True
    except OSError:
        return False


def _lan_ips():
    """Non-loopback SANs that belong to THIS host (SERVER_IPS may also list
    other machines, e.g. the dev PC and the Raspberry Pi)."""
    return [ip for ip in os.environ.get("SERVER_IPS", "").split()
            if not ip.startswith("127.") and ip != "::1" and _is_local(ip)]


@pytest.mark.parametrize("ip", _lan_ips() or [pytest.param(None, marks=pytest.mark.skip(
    reason="no LAN IP in SERVER_IPS"))])
def test_debug_listener_is_not_reachable_on_lan_ip(ip):
    """1883 is published on 127.0.0.1 only; on the LAN address it must be closed."""
    s = socket.socket()
    s.settimeout(2)
    try:
        assert s.connect_ex((ip, DEBUG_PORT)) != 0, f"{ip}:{DEBUG_PORT} is reachable!"
    finally:
        s.close()


@pytest.mark.parametrize("ip", _lan_ips() or [pytest.param(None, marks=pytest.mark.skip(
    reason="no LAN IP in SERVER_IPS"))])
def test_tls_listener_is_reachable_on_lan_ip(ip):
    with socket.create_connection((ip, TLS_PORT), timeout=WAIT) as raw:
        with tls_context().wrap_socket(raw, server_hostname=ip):
            pass
