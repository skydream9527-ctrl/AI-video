#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ffmpeg 可执行文件统一探测模块（bridge / local_finish 共用，消除两个真相源）。

优先级：
  1. 环境变量 FFMPEG（显式指定，最高优先级）
  2. PATH 中的 ffmpeg
  3. 常见本机安装目录（含剪映定制版、bilibili 版）
同一候选存在多份时，优先选 -encoders 输出里带 libx264 的完整版。
"""
from __future__ import annotations

import glob
import os
import subprocess
from pathlib import Path
from shutil import which


def _candidates() -> list[str]:
    candidates = [os.environ.get("FFMPEG"), which("ffmpeg")]
    for base in (
        Path.home() / ".workbuddy" / "binaries",
        Path("C:/ffmpeg"),
        Path("D:/ffmpeg"),
    ):
        if base.is_dir():
            candidates.extend(str(p) for p in base.rglob("ffmpeg.exe"))
    candidates.extend(glob.glob("D:/JianyingPro/*/ffmpeg.exe"))
    candidates.extend(
        glob.glob(str(Path.home() / "AppData/Roaming/bilibili/ffmpeg/ffmpeg.exe"))
    )
    return candidates


def find_ffmpeg() -> str | None:
    """返回最优 ffmpeg 路径；找不到返回 None。"""
    seen: set[str] = set()
    usable: list[tuple[bool, str]] = []
    for exe in _candidates():
        if not exe or not Path(exe).is_file():
            continue
        key = str(exe).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            out = subprocess.run(
                [exe, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
        except Exception:
            continue
        usable.append(("libx264" in out, str(exe)))
    if not usable:
        return None
    usable.sort(reverse=True)
    return usable[0][1]


def require_ffmpeg() -> str:
    """同 find_ffmpeg，但找不到时直接报错退出。"""
    exe = find_ffmpeg()
    if not exe:
        raise SystemExit(
            "[ffmpeg] 未找到可用 ffmpeg：请把 ffmpeg 加入 PATH，或设置环境变量 FFMPEG 指向 ffmpeg.exe"
        )
    return exe


def parse_out_time(progress: str) -> float:
    """从 ffmpeg -progress 输出取最后一个 out_time（HH:MM:SS.ffffff 或微秒整数），返回秒。"""
    value = None
    for line in progress.splitlines():
        if line.startswith("out_time="):
            value = line.split("=", 1)[1].strip()
    if not value:
        raise SystemExit("[ffmpeg] 未能读取时长，请确认 ffmpeg 能正常解码该文件")
    if ":" in value:
        h, m, s = value.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    return int(value) / 1_000_000


def probe_duration(ffmpeg: str, media: str) -> float:
    """解码一遍视频流，得到实际时长（秒）；不依赖独立的 ffprobe。"""
    p = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(media), "-map", "0:v:0",
         "-f", "null", "-progress", "pipe:1", "-"],
        capture_output=True, text=True, timeout=1800,
    )
    return round(parse_out_time(p.stdout), 3)


if __name__ == "__main__":
    # 供 shell 脚本取路径：FF=$(python pipeline/ffmpeg_path.py)
    print(require_ffmpeg())
