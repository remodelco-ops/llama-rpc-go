"""Local network facts: this PC's addresses and which addresses are private."""

import ipaddress
import re
import socket
import subprocess
import sys


def is_private(ip: str) -> bool:
    """True for loopback, home/office ranges and self-assigned (cable) addresses."""
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_loopback or addr.is_link_local or addr.is_private


def broadcast_targets(ip: str) -> list[str]:
    """Addresses a helper should shout at so a host on the same network hears it.

    The netmask is not known without extra packages, so this covers the
    limited broadcast plus the two common cases: a /24 home network and the
    /16 self-assigned range a direct cable gets.
    """
    targets = ["255.255.255.255"]
    parts = ip.split(".")
    if len(parts) != 4:
        return targets
    if ip.startswith("169.254."):
        targets.append("169.254.255.255")
    else:
        targets.append(".".join(parts[:3] + ["255"]))
    return targets


def _from_commands() -> list[str]:
    found = []
    for argv in (["ip", "-4", "-o", "addr", "show"], ["ifconfig"]):
        try:
            out = subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        found += re.findall(r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", out)
        if found:
            break
    return found


def local_ipv4() -> list[str]:
    """Every non-loopback IPv4 address on this PC, the default route first."""
    found: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # no packet is sent; this only picks a route
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    if not sys.platform.startswith("win"):
        found += _from_commands()
    seen, result = set(), []
    for ip in found:
        if ip in seen or ip.startswith("127.") or ip == "0.0.0.0":
            continue
        seen.add(ip)
        result.append(ip)
    return result
