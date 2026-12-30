#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ffmpeg 可执行文件统一探测模块（bridge / local_finish 共用，消除两个真相源）。

优先级：
  1. 环境变量 FFMPEG（显式指定 ffmpeg 可执行文件，最高优先级）
  2. PATH 中的 ffmpeg
  3. 环境变量 FFMPEG_DIRS 指定的目录（换机器时用它指向自己的安装位置）
  4. 内置候选目录（C:/ffmpeg、D:/ffmpeg、D:/JianyingPro/*、bilibili 目录，可被第 3 步覆盖）
优先选满足生产能力的版本，同等能力沿用上述顺序。只有精简版时仍可用于探测、解码。

FFMPEG_DIRS 写法：多个条目用系统路径分隔符隔开（Windows 用 ;），每个条目可以是一个目录、
一个含通配符的目录（如 D:/JianyingPro/*）或 ffmpeg 可执行文件本身；目录会递归查找。
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from shutil import which

from machine_profile import LOCALAPPDATA

EXE_NAMES = ("ffmpeg.exe", "ffmpeg")
# 内置候选目录：本机常见安装位置；换机器时优先用 FFMPEG_DIRS 覆盖，不必改代码
DEFAULT_DIRS = (
    str(LOCALAPPDATA / "AIVideoTools/ffmpeg/bin"),
    "~/.workbuddy/binaries",
    "C:/ffmpeg",
    "D:/ffmpeg",
    "E:/ffmpeg",
    "C:/JianyingPro/*",
    "D:/JianyingPro/*",
    "E:/JianyingPro/*",
    "~/AppData/Local/JianyingPro",
    "~/AppData/Roaming/bilibili/ffmpeg",
)


def _env_dirs() -> list[str]:
    """解析 FFMPEG_DIRS；未设置时为空列表。"""
    return [p.strip() for p in os.environ.get("FFMPEG_DIRS", "").split(os.pathsep) if p.strip()]


def _expand(entry: str) -> list[Path]:
    """把一个条目展开成实际存在的路径：先按通配符展开，再当作字面路径。"""
    hits = glob.glob(os.path.expanduser(entry))
    return [Path(h) for h in hits] if hits else [Path(os.path.expanduser(entry))]


def _search(root: Path) -> list[str]:
    """在条目指向的目录里递归找 ffmpeg；条目本身是文件时直接采用。"""
    if root.is_file():
        return [str(root)] if root.name.lower() in EXE_NAMES else []
    if root.is_dir():
        return [str(p) for p in root.rglob("ffmpeg*") if p.name in EXE_NAMES]
    return []


def _candidates() -> list[str]:
    candidates = [os.environ.get("FFMPEG"), which("ffmpeg")]
    for entry in _env_dirs() + list(DEFAULT_DIRS):
        for root in _expand(entry):
            candidates += _search(root)
    return candidates


@lru_cache(maxsize=16)
def _probe(exe: str, mtime_ns: int) -> tuple[str, ...]:
    """相同二进制每进程仅探测一次；替换可执行文件后重新检查。"""
    def output(*args: str) -> str:
        return subprocess.run(
            [exe, "-hide_banner", *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10, check=True,
        ).stdout

    encoders = output("-encoders")
    filters = output("-filters")
    missing = []
    for name, listing in (("libx264", encoders), ("aac", encoders),
                          ("tile", filters), ("xfade", filters), ("ass", filters)):
        if not re.search(rf"^\s*\S+\s+{name}\s", listing, re.MULTILINE):
            missing.append(name)
    if not re.search(r"^\s*normalize\s", output("-h", "filter=amix"), re.MULTILINE):
        missing.append("amix normalize")
    return tuple(missing)


def missing_features(exe: str) -> tuple[str, ...]:
    return _probe(exe, Path(exe).stat().st_mtime_ns)


def require_filters(exe, names):
    listing = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True,
                             encoding="utf8", errors="replace", check=True, timeout=15).stdout
    missing = [name for name in names if not re.search(rf"^\s*\S+\s+{name}\s", listing, re.M)]
    if missing:
        raise ValueError(f"{exe} 缺少滤镜 " + "、".join(missing))


def find_ffmpeg() -> str | None:
    """先找能拼图、转场、混音和烧字幕的版本；都不齐全时优先选带 libx264 的版本。"""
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
            missing = missing_features(str(exe))
        except (OSError, subprocess.SubprocessError):
            continue
        if not missing:
            return str(exe)
        usable.append(("libx264" not in missing, str(exe)))
    if not usable:
        return None
    # 保留相同能力下的显式路径优先级。
    usable.sort(key=lambda item: item[0], reverse=True)
    return usable[0][1]


def require_ffmpeg() -> str:
    """同 find_ffmpeg，但找不到时直接报错退出。"""
    exe = find_ffmpeg()
    if not exe:
        raise SystemExit(
            "[ffmpeg] 未找到可用 ffmpeg：请把 ffmpeg 加入 PATH，或设置环境变量 FFMPEG 指向 ffmpeg 可执行文件，"
            "或用 FFMPEG_DIRS 指定安装目录"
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
