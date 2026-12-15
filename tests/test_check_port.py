"""Unit and CLI tests for plugins/firstwright/scripts/check_port.py."""

import errno
import json
import socket
import subprocess
import sys

import pytest

from conftest import SCRIPTS_DIR

SCRIPT = SCRIPTS_DIR / "check_port.py"


def run_check(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_free_port_returns_zero_and_json():
    port = free_port()
    proc = run_check(str(port), "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["port"] == port
    assert data["free"] is True
    assert data["ipv4"] == "free"
    assert data["ipv6"] in ("free", "unavailable")
    assert data["next_free"] is None


def test_occupied_ipv4_port_returns_one_and_next_free():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        proc = run_check(str(port), "--json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["free"] is False
    assert data["ipv4"] == "in_use"
    assert isinstance(data["next_free"], int) and data["next_free"] > port


def test_occupied_ipv6_port_returns_one():
    try:
        srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    except OSError:
        pytest.skip("IPv6 not available")
    with srv:
        try:
            if hasattr(socket, "IPV6_V6ONLY"):
                srv.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            srv.bind(("::1", 0))
            srv.listen(1)
        except OSError as err:
            if err.errno in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL, errno.EPROTONOSUPPORT):
                pytest.skip("IPv6 loopback not available")
            raise
        port = srv.getsockname()[1]
        proc = run_check(str(port), "--json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["free"] is False
    assert data["ipv6"] == "in_use"
    assert isinstance(data["next_free"], int) and data["next_free"] > port


@pytest.mark.parametrize("bad", ["0", "65536", "-1"])
def test_invalid_port_exits_two(bad):
    proc = run_check(bad)
    assert proc.returncode == 2
