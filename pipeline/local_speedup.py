#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对 H3 原生片段做整体变速：画面、原声、口型同步提速，不变调、不重新配音。

用途：004 项目「节奏稍微快一点」。台词由视频模型原生出声，本脚本只压缩时间轴：
  * 视频 setpts=PTS/<factor> 后 fps=24 重采样，并等比例缩放铺满 720x1280；
  * 音频 atempo=<factor>（时域压缩，音高不变），字幕与 BGM 完全不在本层处理。

用法:
  python local_speedup.py <src1.mp4> [src2.mp4 ...] --out DIR [--factor 1.7] [--prefix fast]
输出 <out>/<prefix>_01.mp4 ...，按输入顺序编号。
"""
from __future__ import annotations

import argparse
import math
import pathlib
import subprocess
import tempfile

from ffmpeg_path import require_ffmpeg
from safe_crop import parse_safe_crop


def subtitle_mask_filter(value: dict, factor: float = 1.0) -> str:
    """按成片坐标修补已目视确认的生成字幕，用四周像素插值填充框内区域。"""
    rect, error = parse_safe_crop(value)
    if error or not rect or any(isinstance(value[k], bool) for k in rect):
        raise ValueError(f"subtitle_mask 需要有效的 x/y/w/h 比例框（{error or '参数无效'}）")
    # 对齐到偶数像素，并为 delogo 的边界采样留出空间。
    x = 2 * math.floor(rect["x"] * 360)
    y = 2 * math.floor(rect["y"] * 640)
    right = 2 * math.ceil((rect["x"] + rect["w"]) * 360)
    bottom = 2 * math.ceil((rect["y"] + rect["h"]) * 640)
    if x < 2 or y < 2 or right > 718 or bottom > 1278 or right <= x or bottom <= y:
        raise ValueError("subtitle_mask 必须在 720×1280 画面四边各留至少 2 像素供采样")
    graph = f"delogo=x={x}:y={y}:w={right - x}:h={bottom - y}"
    if "spans" not in value:
        return graph
    # Intervals are seconds in the native clip. delogo runs after setpts and fps.
    spans = value["spans"]
    if not isinstance(spans, list) or not spans:
        raise ValueError("subtitle_mask.spans 须为非空的原片时间段数组")
    terms = []
    for pair in spans:
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(t) not in (int, float) or not math.isfinite(t) for t in pair)
                or not 0 <= pair[0] < pair[1]):
            raise ValueError("subtitle_mask.spans 需要 [开始秒, 结束秒]，以原速片计时")
        terms.append(f"between(t,{pair[0] / factor:.6f},{pair[1] / factor:.6f})")
    return graph + ":enable='" + "+".join(terms) + "'"


def speed_up(src: pathlib.Path, dst: pathlib.Path, factor: float, ffmpeg: str,
             subtitle_mask: dict | None = None) -> None:
    v_filters = []
    if abs(factor - 1.0) > 1e-6:
        v_filters.append(f"setpts=PTS/{factor}")
    v_filters.append(
        "scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,setsar=1,fps=24,format=yuv420p"
    )
    if subtitle_mask is not None:
        if "clip_sha" in subtitle_mask:
            from state import file_sha256

            if file_sha256(src) != subtitle_mask["clip_sha"]:
                raise ValueError("原片已更换，须重新核对 subtitle_mask 位置与时段")
        v_filters.append(subtitle_mask_filter(subtitle_mask, factor))
    graph = "[0:v]" + ",".join(v_filters) + "[v]"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-filter_complex", graph, "-map", "[v]", "-map", "0:a",
    ]
    if abs(factor - 1.0) > 1e-6:
        cmd.extend(["-af", f"atempo={factor}"])
    cmd.extend([
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "24",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
    ])
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        output = pathlib.Path(tmp) / dst.name
        subprocess.run([*cmd, str(output)], check=True)
        output.replace(dst)
    print(f"[speedup] {src.name} -> {dst.name}  factor={factor}  {dst.stat().st_size} bytes")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--factor", type=float, default=1.7,
                    help="变速倍率 [1.0, 2.0]，1.0 表示原速仅统一 720x1280 规格；run-project 会显式传 shots.json 的 speedup.factor")
    ap.add_argument("--prefix", default="fast")
    a = ap.parse_args()
    ffmpeg = require_ffmpeg()
    out = pathlib.Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not 1.0 <= a.factor <= 2.0:
        raise SystemExit("factor 必须落在 [1.0, 2.0]")
    for i, s in enumerate(a.sources, 1):
        src = pathlib.Path(s).resolve()
        if not src.exists():
            raise SystemExit(f"input not found: {src}")
        speed_up(src, out / f"{a.prefix}_{i:02d}.mp4", a.factor, ffmpeg)


if __name__ == "__main__":
    main()
