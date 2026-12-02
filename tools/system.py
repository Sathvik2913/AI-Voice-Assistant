"""Read-only system information: CPU, memory, disks, battery, network,
busiest processes, date and time. Nothing here changes the computer."""

import os
import platform
import socket
import subprocess
import time
from datetime import datetime

import psutil

GB = 1024 ** 3


def _system_drive():
    return os.environ.get("SystemDrive", "C:") + "\\"


def get_live_stats() -> dict:
    """Quick numbers for the dashboard gauges (no blocking CPU sample)."""
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(_system_drive())
    battery = psutil.sensors_battery()
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "ram_percent": memory.percent,
        "disk_percent": disk.percent,
        "battery_percent": round(battery.percent) if battery else None,
        "battery_plugged": battery.power_plugged if battery else None,
    }


def get_system_status() -> dict:
    boot_time = psutil.boot_time()
    uptime_seconds = max(0, int(time.time() - boot_time))
    hours, remainder = divmod(uptime_seconds, 3600)
    minutes = remainder // 60
    memory = psutil.virtual_memory()
    return {
        "ok": True,
        "operating_system": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cpu_usage_percent": psutil.cpu_percent(interval=0.5),
        "ram_total_gb": round(memory.total / GB, 2),
        "ram_used_gb": round(memory.used / GB, 2),
        "ram_usage_percent": memory.percent,
        "uptime": f"{hours} hours {minutes} minutes",
    }


def get_disk_usage() -> dict:
    drives = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        drives.append({
            "drive": part.mountpoint,
            "total_gb": round(usage.total / GB, 1),
            "free_gb": round(usage.free / GB, 1),
            "used_percent": usage.percent,
        })
    return {"ok": True, "drives": drives}


def get_battery_status() -> dict:
    battery = psutil.sensors_battery()
    if battery is None:
        return {"ok": True, "has_battery": False, "message": "This computer has no battery."}
    left = battery.secsleft
    if battery.power_plugged or left in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) or left < 0:
        remaining = None
    else:
        remaining = f"{left // 3600} hours {(left % 3600) // 60} minutes"
    return {"ok": True, "has_battery": True, "percent": round(battery.percent),
            "plugged_in": bool(battery.power_plugged), "time_remaining": remaining}


def _wifi_name():
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True,
                             text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "SSID":
            return value.strip() or None
    return None


def _internet_reachable():
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=2):
            return True
    except OSError:
        return False


def get_network_status() -> dict:
    stats = psutil.net_if_stats()
    addresses = psutil.net_if_addrs()
    connected = []
    for name, st in stats.items():
        if not st.isup or name.lower().startswith(("loopback", "vethernet")):
            continue
        ipv4 = [a.address for a in addresses.get(name, []) if a.family == socket.AF_INET
                and not a.address.startswith("169.254.")]
        if ipv4:
            connected.append({"adapter": name, "ip": ipv4[0], "speed_mbps": st.speed or None})
    io = psutil.net_io_counters()
    return {
        "ok": True,
        "internet_reachable": _internet_reachable(),
        "wifi_network": _wifi_name(),
        "connected_adapters": connected,
        "sent_since_boot_gb": round(io.bytes_sent / GB, 2),
        "received_since_boot_gb": round(io.bytes_recv / GB, 2),
    }


def get_top_processes(sort_by="memory", limit=5) -> dict:
    """The programs using the most memory or CPU right now."""
    procs = list(psutil.process_iter(["name", "memory_info"]))
    if sort_by == "cpu":
        for p in procs:
            try:
                p.cpu_percent(None)            # first call primes the counter
            except psutil.Error:
                pass
        time.sleep(0.5)
    rows = {}
    for p in procs:
        try:
            name = p.info["name"] or "unknown"
            mem = (p.info["memory_info"].rss if p.info["memory_info"] else 0) / GB
            cpu = p.cpu_percent(None) / psutil.cpu_count() if sort_by == "cpu" else 0.0
        except psutil.Error:
            continue
        row = rows.setdefault(name, {"name": name, "memory_gb": 0.0, "cpu_percent": 0.0, "processes": 0})
        row["memory_gb"] += mem
        row["cpu_percent"] += cpu
        row["processes"] += 1
    key = "cpu_percent" if sort_by == "cpu" else "memory_gb"
    top = sorted(rows.values(), key=lambda r: r[key], reverse=True)[:limit]
    for row in top:
        row["memory_gb"] = round(row["memory_gb"], 2)
        row["cpu_percent"] = round(row["cpu_percent"], 1)
    return {"ok": True, "sorted_by": sort_by, "programs": top}


def get_current_datetime() -> dict:
    now = datetime.now().astimezone()
    return {"ok": True, "date": now.strftime("%A %d %B %Y"), "time": now.strftime("%H:%M"),
            "iso": now.isoformat(timespec="minutes"), "timezone": now.tzname()}
