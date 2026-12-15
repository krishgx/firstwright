"""Check whether a local TCP port is free on both 127.0.0.1 and ::1.

Usage:
  check_port.py PORT [--json]

Exit codes:
  0  port is free on both 127.0.0.1 and ::1 (or IPv6 unavailable)
  1  port is occupied on at least one loopback address
  2  invalid port argument
"""

import argparse
import errno
import json
import shutil
import socket
import subprocess
import sys

UNAVAILABLE_IPV6 = {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL, errno.EPROTONOSUPPORT}


def _probe_family(host, port, family):
    """Return 'free', 'in_use', or 'unavailable' for one loopback family."""
    try:
        with socket.socket(family, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.15)
            if conn.connect_ex((host, port)) == 0:
                return "in_use"
    except OSError as err:
        if family == socket.AF_INET6 and err.errno in UNAVAILABLE_IPV6:
            return "unavailable"
    try:
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                try:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                except OSError:
                    pass
            sock.bind((host, port))
            return "free"
    except OSError as err:
        if family == socket.AF_INET6 and err.errno in UNAVAILABLE_IPV6:
            return "unavailable"
        return "in_use"


def _owner(port):
    """Best-effort owning process summary via lsof, or None."""
    lsof = shutil.which("lsof")
    if not lsof:
        return None
    try:
        proc = subprocess.run(
            [lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "cp"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    pid, cmd = None, None
    for line in proc.stdout.splitlines():
        if line.startswith("p") and pid is None:
            pid = line[1:]
        elif line.startswith("c") and cmd is None:
            cmd = line[1:]
    if cmd and pid:
        return f"{cmd} (pid {pid})"
    return f"pid {pid}" if pid else None


def check_port(port):
    ipv4 = _probe_family("127.0.0.1", port, socket.AF_INET)
    ipv6 = _probe_family("::1", port, socket.AF_INET6)
    free = ipv4 == "free" and ipv6 in ("free", "unavailable")
    return {"port": port, "free": free, "ipv4": ipv4, "ipv6": ipv6}


def find_next_free(start_port, limit=100):
    for candidate in range(start_port + 1, min(start_port + 1 + limit, 65536)):
        if check_port(candidate)["free"]:
            return candidate
    return None


def inspect_port(port):
    info = check_port(port)
    info["owner"] = None if info["free"] else _owner(port)
    info["next_free"] = None if info["free"] else find_next_free(port)
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="check_port.py",
        description="Check whether a local TCP port is free on both 127.0.0.1 and ::1.",
    )
    parser.add_argument("port", type=int, help="TCP port number (1-65535)")
    parser.add_argument("--json", action="store_true", help="print JSON output")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        print(f"error: port must be between 1 and 65535, got {args.port}", file=sys.stderr)
        return 2
    info = inspect_port(args.port)
    if args.json:
        print(json.dumps(info))
    elif info["free"]:
        print(f"port {info['port']} is free (127.0.0.1: {info['ipv4']}, ::1: {info['ipv6']})")
    else:
        busy = [h for h, s in (("127.0.0.1", info["ipv4"]), ("::1", info["ipv6"])) if s == "in_use"]
        detail = f" ({info['owner']})" if info["owner"] else ""
        nxt = f"; next free port: {info['next_free']}" if info["next_free"] else ""
        print(f"port {info['port']} is in use on {', '.join(busy)}{detail}{nxt}")
    return 0 if info["free"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
