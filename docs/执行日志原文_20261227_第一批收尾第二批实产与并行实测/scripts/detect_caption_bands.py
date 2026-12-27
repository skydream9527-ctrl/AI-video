"""辅助：扫描原片下部区域的近白像素行，定位 H3 自发字幕的垂直位置（只读）。"""
import json
import os
import subprocess
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
TARGETS = [("ep_07", "shot_02"), ("ep_08", "shot_04"),
           ("ep_09", "shot_01"), ("ep_09", "shot_02"), ("ep_09", "shot_05"),
           ("ep_10", "shot_01"), ("ep_10", "shot_02"), ("ep_10", "shot_03"), ("ep_10", "shot_04")]
Y0, H, W = 576, 288, 544  # 0.60~0.90 of 960
out = {}
for ep, sid in TARGETS:
    d = [x for x in os.listdir(BASE) if x.startswith(ep + "_")][0]
    clip = os.path.join(BASE, d, "04_切片视频", sid + ".mp4")
    p = subprocess.run([FF, "-v", "error", "-i", clip,
                        "-vf", f"crop={W}:{H}:0:{Y0},format=gray,fps=1",
                        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
                       capture_output=True)
    buf = p.stdout
    n = len(buf) // (W * H)
    a = np.frombuffer(buf[:n * W * H], dtype=np.uint8).reshape(n, H, W)
    # 近白像素（字幕白字），排除大面积白色背景行
    white = (a >= 232).sum(axis=2)
    hits = []
    for i in range(n):
        rows = np.where((white[i] >= 18) & (white[i] <= 900))[0]
        if len(rows) >= 3:
            hits.append((i, int(rows.min() + Y0), int(rows.max() + Y0),
                         int(white[i][rows].max())))
    out[ep + "_" + sid] = hits
    print(ep, sid, "frames=%d" % n, "candidate rows:", hits)
json.dump(out, open(r"E:\video\pipeline\_work\perf_20261226\caption_bands.json", "w",
                    encoding="utf-8"), ensure_ascii=False, indent=1)
