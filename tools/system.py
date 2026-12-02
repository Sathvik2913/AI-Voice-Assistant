import platform
import time
import psutil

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


def _system_drive():
    import os
    return os.environ.get("SystemDrive", "C:") + "\\"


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
        "ram_total_gb": round(memory.total / (1024 ** 3), 2),
        "ram_used_gb": round(memory.used / (1024 ** 3), 2),
        "ram_usage_percent": memory.percent,
        "uptime": f"{hours} hours {minutes} minutes",
    }
