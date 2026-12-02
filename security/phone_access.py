"""Phone access over the home network (opt-in: PHONE_ACCESS=true in .env).

* Requests from this computer (loopback) work as before.
* Requests from other devices are refused unless PHONE_ACCESS is on, are
  addressed to this computer's LAN address (anti DNS-rebinding), carry the
  pairing key (set as a cookie by the QR-code link), and only reach the small
  set of PHONE_ROUTES (chat, live events, status, planner).
* The pairing key is random, stored next to the database, and can be replaced
  from the dashboard (which un-pairs every phone).
"""

import ipaddress
import secrets
import socket

import psutil

from config import settings

COOKIE_NAME = "jarvis_phone"
COOKIE_MAX_AGE = 30 * 24 * 3600
VIRTUAL_ADAPTER_WORDS = ("vethernet", "vmware", "virtualbox", "hyper-v", "wsl", "loopback",
                         "bluetooth", "docker", "vpn", "tailscale", "zerotier")

# (method, path) a paired phone may use. Everything else is dashboard-only.
PHONE_ROUTES = {
    ("GET", "/phone"), ("GET", "/phone/manifest.json"), ("GET", "/favicon.ico"),
    ("GET", "/api/events"), ("GET", "/api/state"), ("GET", "/api/system"),
    ("GET", "/api/planner"), ("POST", "/api/chat"),
}


def _key_file():
    return settings.database_path.parent / "phone_key.txt"


def get_key():
    path = _key_file()
    if path.exists():
        key = path.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    return rotate_key()


def rotate_key():
    path = _key_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(32)
    path.write_text(key, encoding="utf-8")
    return key


def key_matches(candidate):
    return bool(candidate) and secrets.compare_digest(str(candidate), get_key())


def is_loopback(client_host):
    try:
        return ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        return False


def lan_addresses():
    """Private IPv4 addresses of real network adapters (Wi-Fi, Ethernet)."""
    stats = psutil.net_if_stats()
    found = []
    for name, addrs in psutil.net_if_addrs().items():
        if any(w in name.lower() for w in VIRTUAL_ADAPTER_WORDS):
            continue
        if name in stats and not stats[name].isup:
            continue
        for a in addrs:
            if a.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(a.address)
            if ip.is_private and not ip.is_link_local and not ip.is_loopback:
                found.append(a.address)
    return found


def pairing_urls():
    key = get_key()
    return [f"http://{ip}:{settings.port}/phone?key={key}" for ip in lan_addresses()]
