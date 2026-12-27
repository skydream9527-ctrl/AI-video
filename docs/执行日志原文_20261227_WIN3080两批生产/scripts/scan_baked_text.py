# -*- coding: utf-8 -*-
"""用 ffmpeg 原始像素以 4fps 扫描 mp4 中的白字黑边（H3 自发字幕常见样式）。
输出每个字幕带的活跃时段 spans 与包围盒（比例坐标），不修改任何文件。
用法: python scan_baked_text.py <mp4> [mp4 ...]
"""
import pathlib
import subprocess
import sys

FF = r"C:\Users\Zz\AppData\Local\AIVideoTools\ffmpeg\bin\ffmpeg.exe"
W, H = 272, 480

# 覆盖常见字幕区（避开最上方灯光与高亮，但包含中部偏下区域）
BANDS = [("mid_low", 0.55, 0.86), ("center", 0.30, 0.55)]


def scan(clip: pathlib.Path):
    dur_raw = subprocess.check_output([
        r"C:\Users\Zz\AppData\Local\AIVideoTools\ffmpeg\bin\ffprobe.exe",
        "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)
    ]).decode().strip()
    dur = float(dur_raw)
    cmd = [FF, "-nostdin", "-loglevel", "error", "-i", str(clip), "-vf", f"fps=4,scale={W}:{H}",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.check_output(cmd)
    fsize = W * H * 3
    out = []
    for tag, y0, y1 in BANDS:
        active, boxes = [], []
        for i in range(len(raw) // fsize):
            buf = raw[i * fsize:(i + 1) * fsize]
            xs, ys = [], []
            for y in range(int(y0 * H), int(y1 * H)):
                row = y * W * 3
                for x in range(int(0.08 * W), int(0.92 * W)):
                    idx = row + x * 3
                    if buf[idx] > 232 and buf[idx + 1] > 232 and buf[idx + 2] > 232:
                        l = row + max(0, x - 2) * 3
                        if buf[l] < 120:
                            xs.append(x / W)
                            ys.append(y / H)
            if len(xs) >= 10:
                active.append(round(i / 4.0, 2))
                boxes.append((min(xs), min(ys), max(xs), max(ys)))
        if not boxes:
            continue
        spans = []
        for t in active:
            if spans and t - spans[-1][1] <= 0.55:
                spans[-1][1] = round(min(dur, t + 0.25), 2)
            else:
                spans.append([t, round(min(dur, t + 0.25), 2)])
        out.append({
            "band": tag,
            "spans": spans,
            "box": {
                "x": round(max(0.01, min(b[0] for b in boxes) - 0.025), 3),
                "y": round(max(0.01, min(b[1] for b in boxes) - 0.012), 3),
                "w": round(min(0.97, max(b[2] for b in boxes) + 0.025) - max(0.01, min(b[0] for b in boxes) - 0.025), 3),
                "h": round(min(0.97, max(b[3] for b in boxes) + 0.012) - max(0.01, min(b[1] for b in boxes) - 0.012), 3),
            },
        })
    return out


if __name__ == "__main__":
    import json
    for arg in sys.argv[1:]:
        p = pathlib.Path(arg)
        print(p.parent.parent.parent.name[:5], p.name, json.dumps(scan(p), ensure_ascii=False), flush=True)
