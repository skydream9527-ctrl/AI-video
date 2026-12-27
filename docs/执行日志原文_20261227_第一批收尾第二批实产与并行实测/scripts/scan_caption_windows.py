"""在原片字幕带内以 8fps 精扫 H3 自发字幕出现的时间窗，用于收紧掩膜 spans。"""
import json
import os
import subprocess
import sys
import numpy as np
sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
WORK = r"E:\video\pipeline\_work\perf_20261226"
P = json.load(open(os.path.join(WORK, "mask_patches.json"), encoding="utf-8"))
FPS = 8
out = {}
for key, item in P.items():
    m = item["mask"]
    y0 = int(m["y"] * 960)
    h = int(m["h"] * 960)
    p = subprocess.run([FF, "-v", "error", "-i", item["mask"] and
                        json.load(open(os.path.join(WORK, "caption_all.json"), encoding="utf-8"))[key]["clip"],
                        "-vf", f"crop=400:{h}:72:{y0},format=gray,fps={FPS}",
                        "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"], capture_output=True)
    W, H = 400, h
    n = len(p.stdout) // (W * H)
    a = np.frombuffer(p.stdout[:n * W * H], dtype=np.uint8).reshape(n, H, W)
    white = (a >= 220).sum(axis=2)
    # 字幕白字：若干行有 8~180 个近白像素，且该行不是整行发白
    score = ((white >= 8) & (white <= 180)).sum(axis=1)
    hits = [round(i / FPS, 3) for i, s in enumerate(score) if s >= max(3, h // 8)]
    # 合并相邻（<=0.5s）为时间窗
    spans = []
    for t in hits:
        if spans and t - spans[-1][1] <= 0.5:
            spans[-1][1] = t
        else:
            spans.append([t, t])
    print(key, "y=%d h=%d frames=%d" % (y0, h, n), "hits=", hits, "spans=", spans)
    out[key] = {"hits": hits, "spans": spans, "score_max": int(score.max())}
json.dump(out, open(os.path.join(WORK, "caption_windows.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
