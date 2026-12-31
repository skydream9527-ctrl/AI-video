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
import re
import subprocess
import tempfile

from ffmpeg_path import require_ffmpeg
from safe_crop import parse_safe_crop


def _box(value):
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
    return x, y, right - x, bottom - y


def _windows(src, ffmpeg, spans, timing):
    """给原片每帧标记是否带字，再按成片的时间滤镜选帧。直接换算秒数可能错一帧。"""
    terms = "+".join(f"between(T,{a - 1e-8},{b + 1e-8})" for a, b in spans)
    vf = f"crop=2:2:0:0,format=gray,geq=lum='255*({terms})',{timing}"
    raw = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(src), "-vf", vf,
                                   "-an", "-f", "rawvideo", "pipe:1"])
    # 每帧只需一个标记像素。相邻时段在变速后也必须留有无字参考帧。
    windows = [(m.start(), m.end() - 1) for m in re.finditer(rb"\xff+", raw[::4])]
    if len(windows) != len(spans) or windows[0][0] == 0 or windows[-1][1] == len(raw) // 4 - 1:
        raise ValueError("每个修补时段变速后须有画面，且两侧须留有无字帧")
    return windows


def _offsets(travel):
    # 单个位移描述线性运镜。变速运镜可给出等间隔采样点，逐点指向后一张干净帧。
    if not isinstance(travel, list) or not travel:
        raise ValueError("travel_px 需要非空位移列表")
    for entry in travel:
        if not isinstance(entry, list) or len(entry) < 2:
            raise ValueError("travel_px 每段需一个位移或至少两个采样点")
        if isinstance(entry[0], list):
            yield from entry
        else:
            yield entry


def subtitle_mask_filter(value: dict, factor: float = 1.0) -> str | None:
    """默认采用周边插值。邻帧修补只做参数校验，具体帧号需读取原片。"""
    x, y, w, h = _box(value)
    graph = f"delogo=x={x}:y={y}:w={w}:h={h}"
    if "travel_px" in value:
        travel = value["travel_px"]
        if (not value.get("clip_sha") or not isinstance(travel, list)
                or not isinstance(value.get("spans"), list) or len(travel) != len(value["spans"])
                or any(not isinstance(p, list) or len(p) != 2 or
                       any(type(d) is not int or abs(d) > limit
                           for d, limit in zip(p, (min(x, 720 - x - w), min(y, 1280 - y - h))))
                       for p in _offsets(travel))):
            raise ValueError("travel_px 需绑定 clip_sha，逐时段指定两侧干净帧间的位移 [dx,dy]，不得越界")
    if "spans" not in value:
        return graph
    # Intervals are seconds in the native clip. delogo runs after setpts and fps.
    spans = value["spans"]
    if not isinstance(spans, list) or not spans:
        raise ValueError("subtitle_mask.spans 须为非空的原片时间段数组")
    terms = []
    for i, pair in enumerate(spans):
        if (not isinstance(pair, list) or len(pair) != 2
                or any(type(t) not in (int, float) or not math.isfinite(t) for t in pair)
                or not 0 <= pair[0] < pair[1]):
            raise ValueError("subtitle_mask.spans 需要 [开始秒, 结束秒]，以原速片计时")
        if "travel_px" in value and i and pair[0] <= spans[i - 1][1]:
            raise ValueError("修补时段须按时间排序且不重叠")
        terms.append(f"between(t,{pair[0] / factor:.6f},{pair[1] / factor:.6f})")
    if "travel_px" in value:
        return None
    return graph + ":enable='" + "+".join(terms) + "'"


def _patches(src, ffmpeg, filters, mask, windows, path):
    """从变速后每个窗口紧邻的两张无字帧取样，沿实测位移插值，羽化边缘。"""
    try:
        import numpy as np
    except ImportError as exc:
        raise ValueError("邻帧修补需要 numpy") from exc

    x, y, w, h = _box(mask)
    yy, xx = np.mgrid[:h, :w]
    edge = np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy])
    alpha = np.clip(edge / 10, 0, 1).astype(np.float32)
    with path.open("wb") as out:
        for (start, end), entry in zip(windows, mask["travel_px"]):
            px, py = [max(abs(p[i]) for p in _offsets([entry])) for i in (0, 1)]
            cw, ch = w + 2 * px, h + 2 * py
            vf = (f"{filters},trim=start_frame={start-1}:end_frame={end+2},"
                  f"setpts=PTS-STARTPTS,format=yuv444p,crop={cw}:{ch}:{x-px}:{y-py}")
            raw = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(src), "-vf", vf,
                                           "-an", "-f", "rawvideo", "pipe:1"])
            if len(raw) != (end - start + 3) * 3 * ch * cw:
                raise ValueError("修补时段超出视频或缺少干净参考帧")
            frames = np.frombuffer(raw, np.uint8).reshape(-1, 3, ch, cw)
            out.seek(start * 3 * w * h)

            def sample(ref, dx, dy):
                u, v = px + round(dx), py + round(dy)
                return ref[:, v:v+h, u:u+w].astype(np.float32)

            track = isinstance(entry[0], list)
            if track:
                knots = np.linspace(1, len(frames) - 2, len(entry))
                xs, ys = zip(*entry)
            for i, frame in enumerate(frames[1:-1], 1):
                t = i / (len(frames) - 1)
                base = sample(frame, 0, 0)
                if track:
                    patch = sample(frames[-1], np.interp(i, knots, xs), np.interp(i, knots, ys))
                else:
                    dx, dy = entry
                    patch = ((1 - t) * sample(frames[0], -dx*t, -dy*t)
                             + t * sample(frames[-1], dx*(1-t), dy*(1-t)))
                # 用框边的亮度差补偿灯光变化，避免把白字混入估计。
                patch[0] += np.median((base[0] - patch[0])[edge < 4])
                pixels = base + alpha * (patch - base)
                out.write(np.clip(pixels.round(), 0, 255).astype(np.uint8).tobytes())


def speed_up(src: pathlib.Path, dst: pathlib.Path, factor: float, ffmpeg: str,
             subtitle_mask: dict | None = None) -> None:
    v_filters = []
    if abs(factor - 1.0) > 1e-6:
        v_filters.append(f"setpts=PTS/{factor}")
    # rawvideo 补片从 0 起算。原片视频流比音频晚开始时，也要对齐到同一时间原点。
    fps = "fps=24:start_time=0" if subtitle_mask and "travel_px" in subtitle_mask else "fps=24"
    timing = ",".join([*v_filters, fps])
    # 先按原时间戳选帧，和 _windows 完全一致。部分 ffmpeg 7 构建在裁切后重采样会少一帧。
    v_filters.append(
        f"{fps},scale=720:1280:force_original_aspect_ratio=increase,"
        "crop=720:1280,setsar=1,format=yuv420p"
    )
    if subtitle_mask is not None:
        if "clip_sha" in subtitle_mask:
            from state import file_sha256

            if file_sha256(src) != subtitle_mask["clip_sha"]:
                raise ValueError("原片已更换，须重新核对 subtitle_mask 位置与时段")
        mask_filter = subtitle_mask_filter(subtitle_mask, factor)
        if mask_filter is not None:
            v_filters.append(mask_filter)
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
        if subtitle_mask and "travel_px" in subtitle_mask:
            patch = pathlib.Path(tmp) / "patch.yuv"
            windows = _windows(src, ffmpeg, subtitle_mask["spans"], timing)
            _patches(src, ffmpeg, ",".join(v_filters), subtitle_mask, windows, patch)
            enable = "+".join(f"between(n,{a},{b})" for a, b in windows)
            x, y, w, h = _box(subtitle_mask)
            idx = cmd.index("-filter_complex")
            cmd[idx + 1] = (f"[0:v]{','.join(v_filters)}[base];[base][1:v]"
                            f"overlay=x={x}:y={y}:eof_action=pass:enable='{enable}'[v]")
            cmd[idx:idx] = ["-f", "rawvideo", "-pixel_format", "yuv444p", "-video_size",
                            f"{w}x{h}", "-framerate", "24", "-i", str(patch)]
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
