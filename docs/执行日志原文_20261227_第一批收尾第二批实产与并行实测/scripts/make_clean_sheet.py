"""对未检出字幕的镜头生成下部区域核对拼图（只读）。"""
import json
import os
import subprocess
import sys
sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
WORK = r"E:\video\pipeline\_work\perf_20261226"
REV = r"E:\video\pipeline\_work\review_20261226"
D = json.load(open(os.path.join(WORK, "caption_all.json"), encoding="utf-8"))
tmp = os.path.join(WORK, "_capframes")
os.makedirs(tmp, exist_ok=True)
keys = [k for k in D if not any(620 <= c["y0"] <= 780 for c in D[k]["candidates"])]
print("undetected:", keys)
rows = []
for key in keys:
    rec = D[key]
    n = rec["frames"] / rec["fps"]
    times = [max(0.5, n * f) for f in (0.2, 0.5, 0.8)]
    cells = []
    for i, t in enumerate(times):
        o = os.path.join(tmp, "clean_%s_%d.jpg" % (key, i))
        subprocess.run([FF, "-y", "-v", "error", "-ss", "%.2f" % t, "-i", rec["clip"],
                        "-frames:v", "1", "-vf", "crop=544:220:0:600,scale=340:-1", o], check=True)
        cells.append(o)
    row = os.path.join(REV, "clean_%s.jpg" % key)
    subprocess.run([FF, "-y", "-v", "error"] + sum([["-i", c] for c in cells], []) +
                   ["-filter_complex", "hstack=inputs=3", "-frames:v", "1", row], check=True)
    rows.append(row)
out = os.path.join(REV, "caption_clean_confirm.jpg")
subprocess.run([FF, "-y", "-v", "error"] + sum([["-i", r] for r in rows], []) +
               ["-filter_complex", "vstack=inputs=%d" % len(rows), "-frames:v", "1", out], check=True)
print("ALL", out)
