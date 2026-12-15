#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把门店招牌静帧尾卡干净地接在剪映成片末尾，并顺手做总线电平校准。

用途：剪映 Agent 的「不透明度淡出出场动画」在片尾会产生球形收缩 / 水平细带 / 回亮，
即使后面追加了品牌尾卡，29.4s 之后仍会残留坏画面。本脚本：
  1) 保留剪映画面 0–cut（含剪映字幕与模型原声画面）；
  2) 用 cut 之前的一帧干净画面做静帧底座，0.3s 交叉溶解过渡到静帧尾卡；
  3) 尾卡静止到 total，音频沿用剪映导出（BGM/原声内容不变，仅做总线增益）。
字幕像素（剪映烧录）与 BGM 音轨内容全部保留。

用法:
  python local_brandcard_v1.py <剪映导出.mp4> <尾卡.jpg> <输出.mp4>
         [--cut 29.4] [--dissolve 0.3] [--total 32.5] [--gain=-2dB]

本机 ffmpeg 3.0.1 无 tpad / xfade：用 -loop 1 静图输入 + trim/setpts/concat，
交叉溶解用 rgba alpha fade-in 后 overlay 实现；overlay 的 format=auto 也不支持，用默认 yuv420。
"""
import argparse
import pathlib
import shutil
import subprocess
import tempfile

from ffmpeg_path import require_ffmpeg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("card")
    ap.add_argument("dst")
    ap.add_argument("--cut", type=float, required=True, help="保留剪映画面的截止秒（坏动画开始前）")
    ap.add_argument("--dissolve", type=float, default=0.3)
    ap.add_argument("--total", type=float, required=True, help="成片总时长（秒）")
    ap.add_argument("--gain", default="-2dB")
    a = ap.parse_args()

    ffmpeg = require_ffmpeg()
    src, card, dst = (pathlib.Path(x).resolve() for x in (a.src, a.card, a.dst))
    for p in (src, card):
        if not p.exists():
            raise SystemExit(f"input not found: {p}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    cut, d, total = a.cut, a.dissolve, a.total
    hold = total - cut - d
    if hold <= 0:
        raise SystemExit("total 必须大于 cut + dissolve")

    # 取坏动画开始前的一帧干净画面做静帧底座（独立临时目录，避免并发互相覆盖）
    work = pathlib.Path(tempfile.mkdtemp(prefix="brandcard_"))
    base = work / "_brandcard_base.png"
    subprocess.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{cut - 0.05}", "-i", str(src), "-frames:v", "1", str(base),
    ], check=True)

    graph = (
        f"[0:v]trim=0:{cut},setpts=PTS-STARTPTS[a];"
        f"[1:v]scale=720:1280,setsar=1,format=rgba,split=2[cf][ch];"
        f"[cf]trim=0:{d},setpts=PTS-STARTPTS,fade=t=in:st=0:d={d}:alpha=1[bf];"
        f"[2:v]scale=720:1280,setsar=1,trim=0:{d},setpts=PTS-STARTPTS[c];"
        f"[c][bf]overlay,format=yuv420p[dseg];"
        f"[ch]trim={d}:{d + hold},setpts=PTS-STARTPTS,format=yuv420p[e];"
        f"[a][dseg][e]concat=n=3:v=1:a=0[v]"
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-loop", "1", "-framerate", "24", "-t", f"{d + hold + 0.2}", "-i", str(card),
        "-loop", "1", "-framerate", "24", "-t", f"{d + 0.2}", "-i", str(base),
        "-filter_complex", graph, "-map", "[v]", "-map", "0:a",
        "-af", f"volume={a.gain}",
        "-t", f"{total}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "24",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(dst),
    ]
    print(f"[brandcard] cut {cut}s / dissolve {d}s / hold {hold:.2f}s / total {total}s / gain {a.gain}")
    try:
        subprocess.run(cmd, check=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("[brandcard] output:", dst, dst.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
