"""汇总 resources.csv：全程及关键阶段的 CPU/内存/GPU/显存/磁盘压力。"""
import csv
import datetime as dt
import statistics as st
P = r"E:\video\pipeline\_work\perf_20261226\resources.csv"
rows = []
with open(P, encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        try:
            rows.append({"t": dt.datetime.strptime(r["timestamp"], "%Y-%m-%d %H:%M:%S"),
                         "cpu": float(r["cpu_pct"]), "free": float(r["ram_free_gb"]),
                         "used": float(r["ram_used_gb"]),
                         "gpu": float(r["gpu_pct"]) if r["gpu_pct"] else None,
                         "vram": float(r["vram_used_mb"]) if r["vram_used_mb"] else None,
                         "disk": float(r["disk_bytes_per_sec"]) if r["disk_bytes_per_sec"] else None})
        except (ValueError, KeyError):
            continue
print("samples", len(rows), "from", rows[0]["t"], "to", rows[-1]["t"])
gaps = [(a["t"], b["t"], (b["t"] - a["t"]).total_seconds())
        for a, b in zip(rows, rows[1:]) if (b["t"] - a["t"]).total_seconds() > 20]
print("gaps>20s", gaps[:10], "count", len(gaps))

def stat(name, lo, hi):
    g = [r for r in rows if lo <= r["t"] <= hi]
    if not g:
        print(name, "no samples"); return
    cpu = [r["cpu"] for r in g]; free = [r["free"] for r in g]
    gpu = [r["gpu"] for r in g if r["gpu"] is not None]
    vram = [r["vram"] for r in g if r["vram"] is not None]
    disk = [r["disk"] for r in g if r["disk"] is not None]
    print(name, "n=%d" % len(g),
          "cpu med/max=%.1f/%.1f" % (st.median(cpu), max(cpu)),
          "free min/med=%.1f/%.1f" % (min(free), st.median(free)),
          "gpu med/max=%.0f/%.0f" % (st.median(gpu), max(gpu)) if gpu else "gpu n/a",
          "vram max=%.0f" % max(vram) if vram else "vram n/a",
          "disk med/max=%.1f/%.1f MB/s" % (st.median(disk)/1e6, max(disk)/1e6) if disk else "disk n/a")

all_lo, all_hi = rows[0]["t"], rows[-1]["t"]
stat("FULL", all_lo, all_hi)
stat("H3-batch2", dt.datetime(2026, 12, 26, 23, 21), dt.datetime(2026, 12, 27, 0, 10))
stat("render-bench", dt.datetime(2026, 12, 27, 0, 30), dt.datetime(2026, 12, 27, 0, 45))
