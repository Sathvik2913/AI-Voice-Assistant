"""v0.7: phone pairing/access rules and ADB phone tools (no real phone needed)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.routes as routes
from core.events import EventBus
from security import phone_access
from tools import android
from tools.registry import execute_tool
from tests.test_api import FakeAssistant, FakeVoice, HEADERS

LAN_IP = "192.168.1.50"


@pytest.fixture
def phone(monkeypatch):
    """A client that looks like a phone on the home network."""
    monkeypatch.setattr(routes.settings, "gemini_api_key", "", raising=False)
    monkeypatch.setattr(routes.settings, "phone_access", True, raising=False)
    monkeypatch.setattr(phone_access, "lan_addresses", lambda: [LAN_IP])
    monkeypatch.setattr(routes, "save_chat", lambda *a: None)
    monkeypatch.setattr(routes, "bus", EventBus())
    with TestClient(routes.app, base_url=f"http://{LAN_IP}:8000", client=("192.168.1.77", 40000),
                    follow_redirects=False) as c:
        routes.services.assistant = FakeAssistant()
        routes.services.voice = FakeVoice()
        yield c
    routes.services.assistant = routes.services.voice = None


def pair(client):
    r = client.get(f"/phone?key={phone_access.get_key()}")
    assert r.status_code == 303 and r.headers["location"] == "/phone"
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()
    client.cookies.set(phone_access.COOKIE_NAME, phone_access.get_key())


def test_phone_access_off_by_default(phone, monkeypatch):
    monkeypatch.setattr(routes.settings, "phone_access", False)
    assert phone.get("/phone").status_code == 403


def test_unpaired_phone_is_refused(phone):
    assert phone.get("/api/state").status_code == 401
    page = phone.get("/phone")
    assert page.status_code == 401 and "Scan the QR code" in page.text
    assert phone.get("/phone?key=wrong-key").status_code == 403


def test_wrong_host_is_refused(phone):
    pair(phone)
    assert phone.get("/api/state", headers={"Host": "evil.example.com"}).status_code == 403


def test_paired_phone_can_chat_and_view_status(phone):
    pair(phone)
    assert phone.get("/phone").status_code == 200
    assert phone.get("/api/state").status_code == 200
    assert phone.get("/api/planner").status_code == 200
    r = phone.post("/api/chat", json={"message": "hi"}, headers=HEADERS)
    assert r.status_code == 200
    assert routes.bus.recent()[0]["source"] == "phone"


@pytest.mark.parametrize("method, path", [
    ("POST", "/api/voice/start"), ("GET", "/api/memories"), ("POST", "/api/memories"),
    ("GET", "/api/phone/pairing"), ("POST", "/api/phone/new-key"), ("GET", "/"), ("GET", "/api/history"),
])
def test_paired_phone_cannot_use_dashboard_only_routes(phone, method, path):
    pair(phone)
    assert phone.request(method, path, headers=HEADERS).status_code == 403


def test_new_key_unpairs_phones(phone):
    pair(phone)
    phone_access.rotate_key()
    assert phone.get("/api/state").status_code == 401


def test_dashboard_shows_pairing_qr(monkeypatch):
    monkeypatch.setattr(routes.settings, "phone_access", True, raising=False)
    monkeypatch.setattr(phone_access, "lan_addresses", lambda: [LAN_IP])
    monkeypatch.setattr(routes.settings, "gemini_api_key", "", raising=False)
    with TestClient(routes.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5)) as c:
        p = c.get("/api/phone/pairing").json()
    assert p["enabled"] and p["urls"][0].startswith(f"http://{LAN_IP}:") and "key=" in p["urls"][0]
    assert p["qr_svg"].startswith("data:image/svg+xml")


def test_lan_addresses_skip_virtual_adapters(monkeypatch):
    import socket
    addr = lambda ip: SimpleNamespace(family=socket.AF_INET, address=ip)
    monkeypatch.setattr(phone_access.psutil, "net_if_addrs", lambda: {
        "Wi-Fi": [addr("192.168.1.14")], "vEthernet (WSL)": [addr("172.31.96.1")],
        "VMware Network Adapter VMnet8": [addr("192.168.112.1")], "Ethernet": [addr("169.254.1.2")],
        "Loopback Pseudo-Interface 1": [addr("127.0.0.1")]})
    monkeypatch.setattr(phone_access.psutil, "net_if_stats", lambda: {})
    assert phone_access.lan_addresses() == ["192.168.1.14"]


# --- ADB tools ----------------------------------------------------------------------------

BATTERY = """Current Battery Service state:
  AC powered: false
  USB powered: true
  Wireless powered: false
  status: 2
  level: 76
  scale: 100
  temperature: 312
"""
DF = """Filesystem      Size  Used Avail Use% Mounted on
/dev/block/dm-8 110G   64G   46G  59% /data
"""
NOTIFICATIONS = """
  NotificationRecord(0x0a1 : pkg=com.whatsapp user=UserHandle{0} id=1 tag=null importance=4)
      extras={
        android.title=String (Mum)
        android.text=String (Call me when you're free)
      }
  NotificationRecord(0x0b2 : pkg=com.google.android.gm user=UserHandle{0} id=7 importance=3)
        android.title=String (Your order has shipped)
        android.bigText=SpannableString (Arriving Friday)
  NotificationRecord(0x0a1 : pkg=com.whatsapp user=UserHandle{0} id=1 tag=null importance=4)
        android.title=String (Mum)
        android.text=String (Call me when you're free)
"""


class FakeAdb:
    def __init__(self, devices="List of devices attached\nR5CT123 device product:x model:Galaxy_S23 device:y\n"):
        self.calls, self.devices = [], devices

    def __call__(self, args):
        self.calls.append(args)
        if args[:1] == ["devices"]:
            return self.devices
        cmd = args[3:]
        if cmd == ["getprop", "ro.product.model"]: return "Galaxy S23\n"
        if cmd == ["getprop", "ro.build.version.release"]: return "14\n"
        if cmd == ["dumpsys", "battery"]: return BATTERY
        if cmd == ["df", "-h", "/data"]: return DF
        if cmd[:2] == ["dumpsys", "notification"]: return NOTIFICATIONS
        return ""


@pytest.fixture
def adb(monkeypatch):
    fake = FakeAdb()
    monkeypatch.setattr(android, "_run", fake)
    return fake


def test_parsers():
    assert android.parse_battery(BATTERY) == {"percent": 76, "plugged_in": True, "status": "charging",
                                              "temperature_c": 31.2}
    assert android.parse_storage(DF)["available"] == "46G"
    notes = android.parse_notifications(NOTIFICATIONS)
    assert notes == [{"app": "com.whatsapp", "title": "Mum", "text": "Call me when you're free"},
                     {"app": "com.google.android.gm", "title": "Your order has shipped", "text": "Arriving Friday"}]


def test_phone_status(adb):
    status = execute_tool("get_phone_status", {})
    assert status["ok"] and status["model"] == "Galaxy S23" and status["battery"]["percent"] == 76


def test_phone_actions_use_fixed_commands(adb):
    assert execute_tool("phone_open_app", {"app": "youtube"})["ok"]
    assert adb.calls[-1] == ["-s", "R5CT123", "shell", "monkey", "-p", "com.google.android.youtube",
                             "-c", "android.intent.category.LAUNCHER", "1"]
    assert execute_tool("phone_media_control", {"action": "play_pause"})["ok"]
    assert adb.calls[-1] == ["-s", "R5CT123", "shell", "input", "keyevent", "85"]


def test_phone_actions_are_allowlisted(adb):
    assert execute_tool("phone_open_app", {"app": "com.evil.app"})["ok"] is False
    assert execute_tool("phone_media_control", {"action": "reboot"})["ok"] is False
    assert len(adb.calls) == 0                                       # nothing reached adb


def test_helpful_messages_without_a_ready_phone(monkeypatch):
    real_run = android._run
    monkeypatch.setattr(android, "_run", FakeAdb("List of devices attached\nR5CT123 unauthorized\n"))
    assert "Allow" in execute_tool("get_phone_status", {})["message"]
    monkeypatch.setattr(android, "_run", FakeAdb("List of devices attached\n"))
    assert "No phone is connected" in execute_tool("get_phone_status", {})["message"]
    monkeypatch.setattr(android, "_run", real_run)                    # real adb runner...
    monkeypatch.setattr(android, "find_adb", lambda: None)            # ...but no adb installed
    assert "not installed" in execute_tool("get_phone_status", {})["message"]
