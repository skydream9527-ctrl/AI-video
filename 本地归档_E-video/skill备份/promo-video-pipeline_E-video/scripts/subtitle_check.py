# -*- coding: utf-8 -*-
"""字幕客观像素验收（2026-12-19 顺风顺水35s实测沉淀）。

背景教训：剪映回执说「已加8条字幕」且像素检测证实全部渲染在位，
但字号12在720x1280上单字仅约41px高（画面高3.2%），用户肉眼看片
仍反馈「没有字幕」。**回执可信 ≠ 像素在位 ≠ 用户看得见**，三层都要验。

两种模式：
1) detect  —— 单视频检测：按字色精确匹配统计每条字幕的像素数、
   包围盒、两行结构、单字高度，并输出放大条带图供人工复核。
   python subtitle_check.py detect <video> --at t1,t2,... --out <dir>
   [--color 248,249,250] [--tol 15] [--band 700,1000] [--size 720x1280]
2) diff —— 两视频对比：同一时间点全帧差异 + 字幕带内/带外统计，
   验证返修只动了字幕、没伤画面。
   python subtitle_check.py diff <videoA> <videoB> --at t1,t2,... --out <dir>

判定基准（720x1280 竖版）：
- 每条字幕字色像素 >= 2000 且能分出两行（或单行）结构 → 渲染在位
- 单字高度 >= 60px（画面高 >= 4.7%，剪映字号约 >= 18）→ 肉眼可读
- 单字高度 40px 左右（字号12）→ 在位但太小，必须放大返修
- diff 模式：带外差异像素应为 0（返修字幕不得伤及画面）
"""
import argparse
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import find_ffmpeg, load_config  # noqa: E402


def grab_rgb(ff, video, t, w, h, outdir, tag):
    raw = os.path.join(outdir, f"{tag}_{t:07.3f}.rgb")
    subprocess.run([ff, "-y", "-ss", str(t), "-i", video, "-frames:v", "1",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", raw],
                   capture_output=True, check=True)
    a = np.fromfile(raw, dtype=np.uint8).reshape(h, w, 3).astype(np.int16)
    os.remove(raw)
    return a


def line_bands(mask, min_px=15, min_h=10):
    rows = mask.sum(axis=1)
    bands, inb, s = [], False, 0
    for y, c in enumerate(rows):
        if c > min_px and not inb:
            s, inb = y, True
        elif c <= min_px and inb:
            if y - s > min_h:
                bands.append((s, y, y - s))
            inb = False
    if inb and len(rows) - s > min_h:
        bands.append((s, len(rows), len(rows) - s))
    return bands


def cmd_detect(a):
    ff = find_ffmpeg(load_config())
    w, h = (int(x) for x in a.size.split("x"))
    color = np.array([int(x) for x in a.color.split(",")])
    y0, y1 = (int(x) for x in a.band.split(","))
    os.makedirs(a.out, exist_ok=True)
    ok = True
    for i, t in enumerate(float(x) for x in a.at.split(",")):
        A = grab_rgb(ff, a.video, t, w, h, a.out, "det")
        m = (np.abs(A - color).max(axis=2) < a.tol)
        band = m[y0:y1, :]
        n = int(band.sum())
        ys, xs = np.where(band)
        bands = [(s + y0, e + y0, hh) for s, e, hh in line_bands(band)]
        max_h = max((hh for _, _, hh in bands), default=0)
        bbox = f"x[{xs.min()}-{xs.max()}] y[{ys.min()+y0}-{ys.max()+y0}]" if n else "-"
        verdict = "OK" if (n >= 2000 and max_h >= 60) else (
            "TOO-SMALL(在位但字号过小,需放大)" if n >= 2000 else "MISSING(未渲染!)")
        if verdict != "OK":
            ok = False
        print(f"[{i+1}] t={t:6.2f}s 字色px={n:6d} 行结构={bands} bbox={bbox} → {verdict}")
        # 放大条带图（2倍最近邻，人工复核用）
        strip = os.path.join(a.out, f"strip_{i+1:02d}_t{t:06.2f}.jpg")
        bh = y1 - y0
        subprocess.run([ff, "-y", "-ss", str(t), "-i", a.video, "-frames:v", "1",
                        "-vf", f"crop={w}:{bh}:0:{y0},scale={w*2}:{bh*2}:flags=neighbor",
                        "-q:v", "2", strip], capture_output=True, check=True)
    print("结论:", "全部通过" if ok else "存在缺失或过小字幕，需返修（参考 SKILL.md 字幕节：字号>=18）")
    sys.exit(0 if ok else 1)


def cmd_diff(a):
    ff = find_ffmpeg(load_config())
    w, h = (int(x) for x in a.size.split("x"))
    y0, y1 = (int(x) for x in a.band.split(","))
    os.makedirs(a.out, exist_ok=True)
    ok = True
    for t in (float(x) for x in a.at.split(",")):
        A = grab_rgb(ff, a.video_a, t, w, h, a.out, "da")
        B = grab_rgb(ff, a.video_b, t, w, h, a.out, "db")
        d = (np.abs(A - B).max(axis=2) > 30)
        total = int(d.sum())
        outside = int(d[:y0, :].sum() + d[y1:, :].sum())
        ys, xs = np.where(d)
        bbox = f"x[{xs.min()}-{xs.max()}] y[{ys.min()}-{ys.max()}]" if total else "-"
        if outside > 0:
            ok = False
        print(f"t={t:6.2f}s diff_px={total:7d} 带外px={outside:6d} bbox={bbox}"
              + ("  ← 回归!字幕带外有差异" if outside else ""))
    print("结论:", "差异全部落在字幕带内，无回归" if ok else "字幕带外存在差异，逐项排查")
    sys.exit(0 if ok else 1)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("detect", help="单视频字幕像素检测")
    d.add_argument("video")
    d.add_argument("--at", required=True, help="每条字幕中段时间点，逗号分隔")
    d.add_argument("--out", required=True)
    d.add_argument("--color", default="248,249,250", help="字色RGB，默认剪映白#F8F9FA")
    d.add_argument("--tol", type=int, default=15)
    d.add_argument("--band", default="700,1000", help="字幕带y范围")
    d.add_argument("--size", default="720x1280")
    d.set_defaults(fn=cmd_detect)
    f = sub.add_parser("diff", help="两版视频字幕带差异对比")
    f.add_argument("video_a")
    f.add_argument("video_b")
    f.add_argument("--at", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--band", default="700,1000")
    f.add_argument("--size", default="720x1280")
    f.set_defaults(fn=cmd_diff)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
