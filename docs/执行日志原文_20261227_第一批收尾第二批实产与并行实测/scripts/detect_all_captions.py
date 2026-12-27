"""扫描第二批 17 镜原片下部，定位 H3 自发中文字幕的垂直位置与时间跨度（只读）。

输出 caption_all.json：每镜 {duration, fps, candidates:[{t,y0,y1,h,maxwhite}]}
"""
import json
import os
import subprocess
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
FF = r"C:\Users\123\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
BASE = r"E:\video\视频项目\顺风顺水休闲洗浴\campaigns\v3test20\episodes"
OUT = r"E:\video\pipeline\_work\perf_20261226\caption_all.json"
EPS = ("ep_07", "ep_08", "ep_09", "ep_10")
Y0, H, W, FPS = 480, 384, 544, 2  # 0.50~0.90 of 960, 2fps

out = {}
for ep in EPS:
    d = [x for x in os.listdir(BASE) if x.startswith(ep + "_")][0]
    vd = os.path.join(BASE, d, "04_切片视频")
    for fn in sorted(os.listdir(vd)):
        if not fn.endswith(".mp4"):
            continue
        sid = fn[:-4]
        clip = os.path.join(vd, fn)
        p = subprocess.run([FF, "-v", "error", "-i", clip,
                            "-vf", f"crop={W}:{H}:0:{Y0},format=gray,fps={FPS}",
                            "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"],
                           capture_output=True)
        n = len(p.stdout) // (W * H)
        a = np.frombuffer(p.stdout[:n * W * H], dtype=np.uint8).reshape(n, H, W)
        white = (a >= 232).sum(axis=2)
        cands = []
        for i in range(n):
            rows = np.where((white[i] >= 18) & (white[i] <= 900))[0]
            if len(rows) < 3:
                continue
            # 取最长连续段，字幕白字通常 20~55 行且下方无整片高亮
            runs, cur = [], [rows[0], rows[0]]
            for r in rows[1:]:
                if r - cur[1] <= 3:
                    cur[1] = r
                else:
                    runs.append(cur)
                    cur = [r, r]
            runs.append(cur)
            best = max(runs, key=lambda q: q[1] - q[0])
            h = int(best[1] - best[0] + 1)
            if 15 <= h <= 60 and white[i][best[0]:best[1] + 1].max() >= 40:
                cands.append({"t": round(i / FPS, 2), "y0": int(best[0] + Y0),
                              "y1": int(best[1] + Y0), "h": h,
                              "maxwhite": int(white[i][best[0]:best[1] + 1].max())})
        key = ep + "_" + sid
        out[key] = {"frames": n, "fps": FPS, "clip": clip, "candidates": cands}
        ys = sorted(set((c["y0"] // 8 * 8, c["y1"] // 8 * 8) for c in cands))
        print(key, "frames=%d" % n, "hits=%d" % len(cands),
              "t=", [c["t"] for c in cands], "ybands=", ys)
json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
