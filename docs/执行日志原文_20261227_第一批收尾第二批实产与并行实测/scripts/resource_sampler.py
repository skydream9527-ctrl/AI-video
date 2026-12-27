"""WIN-4090D 资源采样：ctypes 取 CPU/内存，nvidia-smi 取 GPU/显存，Get-Counter 取磁盘吞吐。"""
import ctypes
import csv
import os
import subprocess
import time
from datetime import datetime

OUT = r"E:\video\pipeline\_work\perf_20261226\resources.csv"
HEADER = ["timestamp", "cpu_pct", "ram_free_gb", "ram_used_gb", "gpu_pct",
          "vram_used_mb", "disk_bytes_per_sec"]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]


def ft(v):
    return (v.dwHighDateTime << 32) | v.dwLowDateTime


k = ctypes.windll.kernel32


def times():
    i, ke, u = FILETIME(), FILETIME(), FILETIME()
    k.GetSystemTimes(ctypes.byref(i), ctypes.byref(ke), ctypes.byref(u))
    return ft(i), ft(ke) + ft(u)


def mem():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    k.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.ullAvailPhys / (1024 ** 3), (m.ullTotalPhys - m.ullAvailPhys) / (1024 ** 3)


def gpu():
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                            "--format=csv,noheader"], capture_output=True, text=True, timeout=10)
        a, b = p.stdout.strip().split(",")
        return float("".join(c for c in a if c.isdigit() or c == ".")), \
            float("".join(c for c in b if c.isdigit() or c == "."))
    except Exception:
        return None, None


def disk():
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "(Get-Counter '\\PhysicalDisk(_Total)\\Disk Bytes/sec').CounterSamples.CookedValue"],
                           capture_output=True, text=True, timeout=10)
        return float(p.stdout.strip().splitlines()[-1])
    except Exception:
        return None


need_header = not os.path.isfile(OUT) or os.path.getsize(OUT) == 0
f = open(OUT, "a", newline="", encoding="utf-8")
w = csv.writer(f)
if need_header:
    w.writerow(HEADER)
    f.flush()
prev = times()
while True:
    time.sleep(4)
    try:
        cur = times()
        dt = cur[1] - prev[1]
        cpu = 100.0 * (1 - (cur[0] - prev[0]) / dt) if dt > 0 else 0
        prev = cur
        free, used = mem()
        gp, vm = gpu()
        dk = disk()
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), round(cpu, 1),
                    round(free, 2), round(used, 2), gp, vm, round(dk) if dk else ""])
        f.flush()
    except Exception as e:
        print("sample error", e, flush=True)
