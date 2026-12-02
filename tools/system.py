import platform
import time
import psutil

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
