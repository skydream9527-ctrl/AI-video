#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双机兼容探测：GPU、ComfyUI 共享目录、剪映 runtime、听写默认设备。

两台 Windows 路径和显存不同，脚本不得写死 D:\\video / E:\\video，也不得假设
只有 24GB 卡才需要显存交接。本模块只做探测与建议，不改系统配置。

环境变量（均可选）：
  AIVIDEO_MACHINE_ID     机器 ID，建议 WIN-4090D / WIN-3080
  AIVIDEO_ASR_DEVICE     覆盖听写设备：auto / cuda / cpu
  COMFYUI_SHARED         ComfyUI 共享数据目录
  JIANYING_MCP_SERVER    剪映 MCP server.mjs 绝对路径
  FFMPEG / FFMPEG_DIRS   见 ffmpeg_path.py
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
JY_RUNTIME = LOCALAPPDATA / "JianyingHubMCP" / "runtime-builds"
JY_STATE_LEGACY = LOCALAPPDATA / "JianyingHubMCP" / "shared-backend.json"


def gpu_info() -> dict:
    """返回 {name, vram_gb}；无 nvidia-smi 时两项为 None。"""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return {"name": None, "vram_gb": None}
        line = r.stdout.strip().splitlines()[0]
        name, _, mem = line.partition(",")
        vram = None
        try:
            # nvidia-smi nounits 的 memory.total 单位是 MiB
            vram = round(float(mem.strip()) / 1024.0, 1)
        except ValueError:
            vram = None
        return {"name": name.strip() or None, "vram_gb": vram}
    except Exception:
        return {"name": None, "vram_gb": None}


def default_asr_device() -> str:
    """听写默认走 CPU：H3 出片后 3080 12GB / 4090D 24GB 都容易和 Whisper 抢显存。

    可用 AIVIDEO_ASR_DEVICE 或命令行 --asr-device 覆盖。
    """
    override = (os.environ.get("AIVIDEO_ASR_DEVICE") or "").strip().lower()
    if override in ("auto", "cuda", "cpu"):
        return override
    return "cpu"


def comfy_shared_candidates() -> list[Path]:
    """ComfyUI 共享目录候选：环境变量优先，再扫常见盘符与 Desktop 默认位置。"""
    out: list[Path] = []
    env = (os.environ.get("COMFYUI_SHARED") or "").strip()
    if env:
        out.append(Path(env))
    out.append(LOCALAPPDATA / "Comfy-Desktop" / "ComfyUI-Shared")
    for drive in "CDEFG":
        out.append(Path(f"{drive}:/Comfy-Desktop/ComfyUI-Shared"))
        out.append(Path(f"{drive}:/ComfyUI-Shared"))
    seen: set[str] = set()
    uniq: list[Path] = []
    for p in out:
        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def find_comfy_shared() -> Path | None:
    for p in comfy_shared_candidates():
        if p.is_dir():
            return p
    return None


def jianying_runtime_server() -> Path | None:
    """与 jy_runtime.mjs 同一套发现规则：显式覆盖 → runtime-builds 最新 server.mjs。"""
    override = (os.environ.get("JIANYING_MCP_SERVER") or "").strip()
    if override and Path(override).is_file():
        return Path(override)
    if not JY_RUNTIME.is_dir():
        return None
    builds = []
    for child in JY_RUNTIME.iterdir():
        server = child / "server.mjs"
        if child.is_dir() and server.is_file():
            builds.append((child.stat().st_mtime, server))
    if not builds:
        return None
    builds.sort(reverse=True)
    return builds[0][1]


def jianying_legacy_state() -> dict:
    """旧 shared-backend.json，仅作旁证，不再作为 check 通过条件。"""
    if not JY_STATE_LEGACY.is_file():
        return {"exists": False, "path": str(JY_STATE_LEGACY)}
    try:
        data = json.loads(JY_STATE_LEGACY.read_text(encoding="utf-8"))
    except Exception as e:
        return {"exists": True, "path": str(JY_STATE_LEGACY), "error": str(e)}
    return {"exists": True, "path": str(JY_STATE_LEGACY), "pid": data.get("pid"),
            "port": data.get("port"), "version": data.get("version")}


def profile_summary() -> dict:
    gpu = gpu_info()
    runtime = jianying_runtime_server()
    shared = find_comfy_shared()
    return {
        "gpu": gpu,
        "asr_device_default": default_asr_device(),
        "comfy_shared": str(shared) if shared else None,
        "jianying_runtime": str(runtime) if runtime else None,
        "jianying_legacy": jianying_legacy_state(),
        "memory_bridge_required": True,
    }
