#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
视频流水线打通层：ComfyUI(HTTP API) <-> 剪映(官方 MCP)。

设计依据（全流程汇总_流程_日志_提示词.md 第 2 节 / 第 6 节）：
  * ComfyUI 用 /prompt 异步提交 + /history 轮询，绕开 MCP 的 110 秒静默超时；
  * 剪映草稿加密，所有剪辑改动只能经官方 MCP，本脚本只读它的状态、不直接改工程；
  * 两端之间的确定性工作（预拼、混音、质检）留在本机，不交给剪辑 Agent。

命令：
  check                          两端连通性自检（只读）
  status                         ComfyUI 服务 / 版本 / 显存
  stage <file>                   上传素材到 ComfyUI 的 input/（返回可用文件名）
  run <workflow_api.json>        提交 API 格式工作流，等待完成并下载产物
                                 --out DIR  产物目录（默认 ./pipeline/output）
                                 --timeout  轮询上限秒数（默认 5400）
  run-project <shots.json>      一条命令跑完出片段：上传首帧 → 串行出片 → 逐段听写质检
                                 （不合格按原因处置后换 seed 重出）→ 整体变速 → 变速后听写，可中断续跑
                                 运行记录写 <项目>/state.json（不回写 shots.json）；单镜失败记账后继续，
                                 结束时退出码 0 全部完成 / 5 有镜头未完成
                                 --i2v --only <id...> --force --retry N --timeout 秒
                                 --asr-device cpu|auto|cuda（默认 cpu，两台 Windows 通用） --no-vad
                                 老项目缺 lines 自动从 subtitle[].text 回填；缺 speedup 报错提示补字段

环境变量：COMFYUI_URL（默认 http://127.0.0.1:8188）
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
import shutil
import production_guard
from dataclasses import dataclass, replace
from typing import Callable
from pathlib import Path
from urllib import error, parse, request

from ffmpeg_path import find_ffmpeg, missing_features, require_ffmpeg
from subtitle_font import locate as subtitle_font

from build_workflows import build, set_first_frame
from check_shots import check as check_shots, long_silent_tail, report
from local_speedup import speed_up
from machine_profile import (
    default_asr_device,
    find_comfy_shared,
    gpu_info,
    jianying_legacy_state,
    jianying_runtime_server,
)
import qa_shot
import runlog
import state as ledger
import photo_motion
import shot_spec
import visual_review
from store_locator import store_subdir

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

COMFY_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
LOCALAPPDATA = os.environ.get(
    "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
)
JY_RUNTIME = Path(LOCALAPPDATA) / "JianyingHubMCP" / "runtime-builds"
MCP_CONFIG = Path.home() / ".workbuddy" / "mcp.json"
# 剪映 Agent 桥接注册文件（含 app/pid/port/token/version）；MCP 靠它发现本地服务。
# 缺失或 pid 已退出 = native_bridge_unavailable 的根因（12-10 实测，只把窗口调前台不会重建）
JY_BRIDGE_FILE = Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "infinite-canvas-native-bridge.json"


# ---------- ComfyUI ----------

def http_get(path: str, timeout: int = 5):
    with request.urlopen(COMFY_URL + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def comfy_status() -> dict:
    try:
        s = http_get("/system_stats", timeout=3)
        if not isinstance(s, dict) or not isinstance(s.get("system"), dict) or not isinstance(s.get("devices"), list):
            return {"ok": False, "error": "端口响应不符合 ComfyUI /system_stats 格式"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    dev = (s.get("devices") or [{}])[0]
    return {
        "ok": True,
        "version": s.get("system", {}).get("comfyui_version", "?"),
        "device": dev.get("name", "?"),
        "vram_free_gb": round(dev.get("vram_free", 0) / 1024 ** 3, 1),
        "vram_total_gb": round(dev.get("vram_total", 0) / 1024 ** 3, 1),
    }


def stage(path: str) -> dict:
    """上传本地图片到 ComfyUI input/，multipart 用标准库手写。"""
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"[stage] 文件不存在: {p}")
    boundary = "----workbuddy" + uuid.uuid4().hex
    crlf = b"\r\n"
    # multipart 必须带 Content-Disposition 名称；缺了会在 ComfyUI 0.42 / 0.47 上 HTTP 500。
    # 文件名直接发 UTF-8，不附加 filename*，避免部分版本解析失败。
    disposition = f'Content-Disposition: form-data; name="image"; filename="{p.name}"'
    body = b"".join([
        f"--{boundary}".encode(), crlf,
        disposition.encode("utf-8"),
        crlf, b"Content-Type: application/octet-stream", crlf, crlf,
        p.read_bytes(), crlf,
        b"--", boundary.encode(), b"--", crlf,
    ])
    req = request.Request(
        COMFY_URL + "/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read().decode("utf-8"))
    return res


def run_workflow(workflow_path: str, out_dir: str, timeout: int, meta: dict | None = None) -> list:
    """meta 传入 dict 时回写 prompt_id 等事实（供 runlog 记录），不改变返回值。"""
    p = Path(workflow_path)
    wf = json.loads(p.read_text(encoding="utf-8-sig"))
    # 允许外层包一层 {"prompt": {...}}
    if isinstance(wf, dict) and "prompt" in wf and isinstance(wf["prompt"], dict):
        wf = wf["prompt"]

    payload = json.dumps({"prompt": wf, "client_id": uuid.uuid4().hex}).encode("utf-8")
    req = request.Request(
        COMFY_URL + "/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    # The scheduler writes the input digest, so retries can resume polling even
    # if ComfyUI renames a newly staged copy of the same input file.
    pending = p.with_suffix(".pending.json")
    key = (meta or {}).get("input_sha") or ledger.text_sha(json.dumps(wf,sort_keys=True))
    if pending.exists():
        prior = json.loads(pending.read_text(encoding="utf-8"))
        if not prior.get("prompt_id"):
            raise SystemExit(f"上次提交未收到任务号，请先核对 ComfyUI 队列和历史，勿重复提交。记录 {pending}")
        if prior["key"] != key or prior.get("url")!=COMFY_URL:
            raise SystemExit(f"尚有其他输入的任务 {prior['prompt_id']}，先复核 {pending}")
        prompt_id = prior["prompt_id"]
    else:
        # A lost POST response cannot safely be retried as a new job.
        qa_shot.save_result(pending, {"key": key, "url": COMFY_URL,
                                     "client_id": json.loads(payload)["client_id"], "prompt_id": None})
        try:
            with request.urlopen(req, timeout=15) as r:
                submitted = json.loads(r.read().decode("utf-8"))
        except error.HTTPError as e:
            if 400 <= e.code < 500 and e.code != 408:
                pending.unlink(missing_ok=True)
            detail = e.read().decode("utf-8", "replace")[:800]
            raise SystemExit(f"[run] 工作流被拒绝（{e.code}）：{detail}")
        prompt_id = submitted.get("prompt_id")
        if not prompt_id:
            raise SystemExit(f"[run] 提交成功但无 prompt_id: {submitted}")
        qa_shot.save_result(pending, {"key": key, "url": COMFY_URL, "prompt_id": prompt_id,
                                     "client_id": json.loads(payload)["client_id"]})
    print(f"[run] 已提交 prompt_id={prompt_id}", flush=True)
    if meta is not None:
        meta["prompt_id"] = prompt_id

    started = time.time()
    history = None
    delay = 3  # 指数退避：3s 起，上限 15s，避免长任务刷请求
    conn_fail = 0  # 连续连接失败计数：ComfyUI 崩溃重启后 prompt_id 永远不会出现，早退不空等
    while time.time() - started < timeout:
        try:
            h = http_get(f"/history/{prompt_id}", timeout=5)
            conn_fail = 0
        except Exception:
            conn_fail += 1
            if conn_fail >= 20:
                raise SystemExit(
                    f"[run] 连续 {conn_fail} 次无法连接 ComfyUI，服务疑似崩溃/重启；"
                    f"prompt_id={prompt_id}，服务恢复后先查 /history 再决定是否重提"
                )
            time.sleep(delay)
            delay = min(delay * 1.5, 15)
            continue
        if prompt_id in h:
            history = h[prompt_id]
            break
        time.sleep(delay)
        delay = min(delay * 1.5, 15)
    else:
        raise SystemExit(f"[run] 超时 {timeout}s，任务可能仍在队列中；用 prompt_id 手工复查 /history")

    status = (history.get("status") or {}).get("status_str", "?")
    print(f"[run] 状态: {status}", flush=True)
    if status not in ("success", "completed"):
        pending.unlink(missing_ok=True)
        print(json.dumps(history.get("status", {}), ensure_ascii=False, indent=2))
        raise SystemExit("[run] 任务未成功，未下载产物")

    if meta is not None:
        meta["poll_sec"] = round(time.time() - started, 3)
    downloading = time.monotonic()
    outdir = Path(out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    saved = []
    for node_id, node_out in (history.get("outputs") or {}).items():
        if (meta or {}).get("output_node") and str(node_id) != str(meta["output_node"]):
            continue
        for key in ("images", "videos", "gifs", "audio"):
            for item in node_out.get(key, []) or []:
                filename = item.get("filename")
                if not filename:
                    continue
                q = parse.urlencode({
                    "filename": filename,
                    "subfolder": item.get("subfolder", ""),
                    "type": item.get("type", "output"),
                })
                with request.urlopen(COMFY_URL + "/view?" + q, timeout=60) as r:
                    data = r.read()
                dest = outdir / Path(filename).name
                if dest.exists():
                    dest = dest.with_name(f"{dest.stem}_{uuid.uuid4().hex[:10]}{dest.suffix}")
                dest.write_bytes(data)
                saved.append(str(dest))
                print(f"[run] 产物: {dest} ({len(data)} bytes)", flush=True)
    if meta is not None:
        meta["download_sec"] = round(time.monotonic() - downloading, 3)
    if not (meta or {}).get("hold_pending"):
        pending.unlink(missing_ok=True)
    return saved


# ---------- 剪映 MCP ----------

def pid_alive(pid) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def jianying_status() -> dict:
    """剪映通道以 runtime-builds/*/server.mjs 为准；shared-backend.json 仅作旧版旁证。"""
    server = jianying_runtime_server()
    legacy = jianying_legacy_state()
    if server is None:
        return {
            "ok": False,
            "alive": False,
            "error": (
                f"未找到剪映 MCP runtime（{JY_RUNTIME}/*/server.mjs）。"
                "请完整启动一次剪映专业版，或设置 JIANYING_MCP_SERVER"
            ),
            "legacy": legacy,
        }
    return {
        "ok": True,
        "alive": True,
        "runtime_dir": str(server.parent),
        "server": str(server),
        "legacy": legacy,
        "version": (legacy.get("version") if isinstance(legacy, dict) else None),
        "pid": legacy.get("pid") if isinstance(legacy, dict) else None,
        "port": legacy.get("port") if isinstance(legacy, dict) else None,
    }


def native_bridge_status() -> dict:
    """读桥接注册文件，只取 pid/port/version/时间；token 不读出、不打印。"""
    info: dict = {"path": str(JY_BRIDGE_FILE), "exists": JY_BRIDGE_FILE.is_file()}
    if not info["exists"]:
        return info
    info["updated"] = time.strftime("%m-%d %H:%M:%S", time.localtime(JY_BRIDGE_FILE.stat().st_mtime))
    try:
        d = json.loads(JY_BRIDGE_FILE.read_text(encoding="utf-8-sig"))
    except Exception as e:
        info["error"] = f"注册文件无法解析: {e}"
        return info
    info.update({"pid": d.get("pid"), "port": d.get("port"), "version": d.get("version")})
    info["pid_alive"] = pid_alive(d.get("pid"))
    return info


def mcp_registered() -> bool:
    if not MCP_CONFIG.exists():
        return False
    try:
        d = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
        return "jianying-hub" in (d.get("mcpServers") or {})
    except Exception:
        return False


def check(*, start_comfy=False) -> int:
    print("=" * 62)
    print("ComfyUI <-> 剪映 打通自检")
    print("=" * 62)

    gpu = gpu_info()
    print("\n[0] 本机")
    print(f"    GPU {gpu.get('name') or '未检测到'}  显存 {gpu.get('vram_gb') or '?'} GB")
    print(f"    听写默认设备 {default_asr_device()}（可用 --asr-device 或 AIVIDEO_ASR_DEVICE 覆盖）")
    print("    12GB / 24GB 都要安装 AIVideoH3MemoryBridge，出片必须串行")

    if start_comfy:
        from comfy_start import ensure
        c = ensure(COMFY_URL, comfy_status)
    else:
        c = comfy_status()
    print("\n[1] ComfyUI  (" + COMFY_URL + ")")
    shared = find_comfy_shared()
    bridge_node = None
    if c["ok"]:
        print(f"    在线  v{c['version']}  {c['device']}")
        print(f"    显存 {c['vram_free_gb']}/{c['vram_total_gb']} GB 空闲")
        print(f"    数据目录 {shared if shared else '未找到（可设 COMFYUI_SHARED）'}")
        try:
            info = http_get("/object_info/AIVideoH3MemoryBridge", timeout=5)
            bridge_node = isinstance(info, dict) and bool(info)
            if start_comfy:
                bridge_node = bridge_node and "AIVideoH3MemoryBridge" in info
            if bridge_node:
                print("    自定义节点 AIVideoH3MemoryBridge 已加载")
            else:
                print("    缺少 AIVideoH3MemoryBridge：把 pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py")
                print("    复制到 ComfyUI custom_nodes/ 后重启服务")
        except Exception:
            bridge_node = False
            print("    缺少 AIVideoH3MemoryBridge：把 pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py")
            print("    复制到 ComfyUI custom_nodes/ 后重启服务")
        if start_comfy:
            node = "MiniMaxH3ImageToVideo"
            try:
                loaded = http_get("/object_info/" + node, timeout=10)
            except Exception:
                loaded = None
            if not isinstance(loaded, dict) or node not in loaded:
                print(f"    当前服务未加载 {node}，请核对 ComfyUI 版本及模型目录")
                bridge_node = False
    else:
        print(f"    离线：{c['error']}")
        print("    → 启动 ComfyUI 后端服务（不是只开 Desktop 外壳），端口默认 8188")

    j = jianying_status()
    print("\n[2] 剪映 MCP runtime（可选，仅人工精修时需要，不计入下方结论）")
    if j.get("ok"):
        print(f"    已发现 {j['server']}")
        legacy = j.get("legacy") or {}
        if legacy.get("exists"):
            print(f"    旧 shared-backend.json 仍在（旁证，不作为通过条件）: {legacy.get('path')}")
    else:
        print(f"    不可用：{j.get('error')}")
        print("    → 完整启动一次剪映专业版，确认 %LOCALAPPDATA%\\JianyingHubMCP\\runtime-builds 下有 server.mjs")

    print("\n[3] WorkBuddy MCP 配置（可选；流水线剪辑走 jy_runtime.mjs，不依赖此项）")
    print(f"    {'已注册 jianying-hub' if mcp_registered() else '未注册'}: {MCP_CONFIG}")

    b = native_bridge_status()
    print("\n[4] 剪映 Agent 桥接（剪辑/导出阶段才需要，不计入下方结论）")
    if not b["exists"]:
        print(f"    未注册：{b['path']} 不存在")
        print("    → 剪辑前请完全退出全部 JianyingPro 进程（含托盘）再重开；只把窗口调到前台无效")
    elif b.get("error"):
        print(f"    {b['error']}")
    elif b.get("pid_alive"):
        print(f"    已注册  pid={b['pid']}  port={b['port']}  更新于 {b['updated']}")
    else:
        print(f"    注册文件残留（pid={b.get('pid')} 已退出，更新于 {b['updated']}）")
        print("    → 剪辑前请完全退出剪映后重开，让桥接重新注册")

    ff = find_ffmpeg()
    print("\n[5] 正式成片渲染 / 质检依赖")
    print(f"    ffmpeg: {ff or '未找到（渲染成片与质检需要）'}")
    font = subtitle_font()
    print(f"    字幕字体: {font or '未找到，请用 FONT 指定中文 ttf/ttc'}")
    try:
        missing = missing_features(ff) if ff else ()
    except (OSError, subprocess.SubprocessError) as exc:
        missing = (f"探测失败 {exc}",)
    if missing:
        print(f"    缺少生产能力：{', '.join(missing)}。请设置 FFMPEG 指向完整版后复查")

    seed_ready = False
    if c["ok"] and bridge_node:
        from hybrid_1080 import check_nodes
        try:
            check_nodes(http_get("/object_info", timeout=30))
            seed_ready = True
            print("    SeedVR2 1080P 节点和权重已就绪")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            print(f"    SeedVR2 超分不可用，请检查 ComfyUI 节点及权重。{exc}")

    ready = c["ok"] and bool(ff) and not missing and bool(font) and bridge_node is not False
    print("\n" + "=" * 62)
    if ready and seed_ready:
        print("结论：ComfyUI、SeedVR2、ffmpeg 和字幕字体已就绪，可以渲染 1080P 成片")
    elif ready:
        print("结论：H3 基础环境就绪，首次渲染剧情仍需配置 SeedVR2")
    else:
        print("结论：通道尚未打通，按上面 → 提示逐项补齐后再跑 check")
    print("=" * 62)
    return 0 if ready else 1


def _migrate_lines(data: dict) -> list[str]:
    """老项目兼容：shots 缺 lines 时从 subtitle[].text 回填（一次性迁移，返回迁移的镜头 id）。"""
    migrated = []
    for shot in data.get("shots") or []:
        if shot.get("lines"):
            continue
        texts = [str(s.get("text") or "").strip() for s in shot.get("subtitle") or []
                 if isinstance(s, dict) and str(s.get("text") or "").strip()]
        if texts:
            shot["lines"] = texts
            migrated.append(shot["id"])
    return migrated


class PartialFailure(SystemExit):
    """部分镜头没做完、其余已完成：退出码 5（设计稿 §4.3）；失败镜头和原因见消息与 state.json。"""

    def __init__(self, message: str, *, retry_fast=()):
        super().__init__(5)
        self.message = message
        self.retry_fast = tuple(retry_fast)

    def __str__(self) -> str:
        return self.message


class _ShotError(Exception):
    """只影响当前镜头的失败（首帧缺失、没产出 mp4）：记账后继续下一镜。"""


@dataclass(frozen=True)
class _RunContext:
    shots_path: Path
    project: Path
    out_dir: Path
    qa_dir: Path
    state_path: Path
    spec: dict
    i2v: bool
    timeout: int
    retry: int
    force: bool
    asr_model: str
    asr_device: str
    vad: bool
    logger: runlog.RunLogger
    on_download: Callable | None = None


def _uses_boost(book: dict, shot: dict) -> bool:
    """静默强约束是一串禁令，只用于旧格式；官方格式不拼接，账本里旧的标记也不算数。"""
    return not shot.get("h3_prompt") and ledger.is_boosted(book, shot["id"])


def _fail_action(result: dict, boosted: bool, official: bool = False) -> tuple[str, bool]:
    """按质检失败原因决定重出策略，返回 (说明, 是否要追加静默强约束)；不改任何入参。"""
    if result.get("extra") and official:
        return "多出人声 → 换 seed；若再失败请调整 h3_action 中台词前后的动作", False
    if result.get("extra"):
        if not boosted:
            return "多出人声 → 追加静默强约束（记在 state.json）并换 seed", True
        return "多出人声（静默约束已加强仍复现）→ 换 seed；若再失败请人工改台词节奏", False
    return "缺句/含混 → 换 seed 重出", False


def _effective_shot(shot: dict, seed: int, boosted: bool) -> dict:
    """本次实际送进工作流的镜头 = 编译产物 + 账本里的 seed / 静默加强；shots.json 原样不动。"""
    audio = shot["audio_prompt"]
    if boosted and not shot.get("h3_prompt") and qa_shot.SILENCE_BOOST not in audio:
        audio = audio.rstrip() + "\n" + qa_shot.SILENCE_BOOST
    return {**shot, "seed": int(seed), "audio_prompt": audio}


def _input_sha(shot: dict, spec: dict, frame_sha: str | None) -> str:
    """同 seed 同输入必然出同一条片；输入指纹 = 提示词 + 时长 + 规格 + 首帧内容。"""
    if "frames" in spec and "fps" in spec and ("frames" in shot or "length" in shot):
        spec = shot_spec.resolve(shot, spec)
    prompts = ("h3_prompt",) if shot.get("h3_prompt") else ("kf_prompt", "motion_prompt", "audio_prompt")
    fields = {k: shot.get(k) for k in (*prompts, "seconds", "frames")}
    return ledger.text_sha(json.dumps(fields, ensure_ascii=False, sort_keys=True),
                           json.dumps(spec, ensure_ascii=False, sort_keys=True),
                           frame_sha or "")


def generation_key(project: Path, shot: dict, spec: dict, i2v: bool) -> str | None:
    """Base inputs, independent of the retry seed or transient silence boost."""
    frame = _find_first_frame(project, shot["first_frame"]) if i2v else None
    if i2v and not frame:
        return None
    return ledger.text_sha(_input_sha(shot, spec, ledger.file_sha256(frame) if frame else None),
                           str(shot["seed"]), str(bool(shot.get("no_dialogue"))), json.dumps(_lines_of(shot), ensure_ascii=False))


def _read_qa(qa_file: Path) -> dict | None:
    if not qa_file.is_file():
        return None
    try:
        return json.loads(qa_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _qa_passed(qa_file: Path, clip: Path) -> bool:
    """听写判通过且确实是这条片：有 clip_sha 时比哈希；老听写没有哈希时沿用旧判断。"""
    cached = _read_qa(qa_file)
    if not cached or cached.get("verdict") != "pass" or not clip.is_file():
        return False
    return not cached.get("clip_sha") or cached["clip_sha"] == ledger.file_sha256(clip)


def _rejudge_cached(clip: Path, qa_file: Path, lines: list[str], qa_dir: Path) -> dict | None:
    """旧片 + 旧听写都在且上次判不通过时，用当前匹配算法重判（不重新听写/生成）。

    004 复盘：3 次「多出人声」不通过按现算法全部是通过，白白重出约 22 分钟 GPU。
    听写必须是这条片的：有 clip_sha 比哈希；老听写没有哈希时，听写早于片子就不重判，返回 None。
    """
    if not clip.is_file():
        return None
    cached = _read_qa(qa_file)
    if not cached or cached.get("verdict") != "fail" or "segments" not in cached:
        return None
    if cached.get("clip_sha"):
        if cached["clip_sha"] != ledger.file_sha256(clip):
            return None
    elif qa_file.stat().st_mtime < clip.stat().st_mtime:
        return None
    result, _ = qa_shot.replay(qa_file, lines, qa_dir)
    return result


def _find_first_frame(project: Path, name: str) -> Path | None:
    assets = project / "02_素材"
    candidates = [assets / "first_frames" / name, assets / name, assets / "raw" / name]
    for anc in project.parents:
        if (anc / "raw_photos").is_dir():
            candidates.append(anc / "raw_photos" / name)
        if (anc / "shared_assets").is_dir():
            candidates.append(anc / "shared_assets" / name)
            break
    for sub in ("raw_photos", "shared_assets"):  # 单条项目经 project.json 的 store_ref 复用门店
        store_dir = store_subdir(project, sub)
        if store_dir:
            candidates.append(store_dir / name)
    return next((p for p in candidates if p.is_file()), None)


def _lines_of(shot: dict) -> list[str]:
    return [str(x) for x in shot.get("lines") or []]


def run_project(shots_path: str, out_dir: str | None, timeout: int, i2v: bool,
                only: list[str] | None, force: bool, retry: int, asr_model: str,
                asr_device: str | None = None, vad: bool = True) -> None:
    """运行记录外壳：每次执行落 run.json + console.log（含失败/中断），详见 runlog 模块说明。"""
    path = Path(shots_path).resolve()
    if not path.is_file():
        raise SystemExit(f"[run-project] shots.json 不存在: {path}")
    asr_device = asr_device or default_asr_device()
    logger = runlog.RunLogger(path, args={
        "i2v": i2v, "only": only, "force": force, "retry": retry, "timeout": timeout,
        "asr_model": asr_model, "asr_device": asr_device, "vad": vad,
    })
    print(f"[runlog] 机器 {logger.machine}，运行记录目录: {logger.run_dir}", flush=True)
    try:
        with logger.capture():
            _run_project_impl(path, out_dir, timeout, i2v, only, force, retry,
                              asr_model, asr_device, vad, logger)
    except PartialFailure as e:
        logger.finish("partial", str(e))
        print(f"[runlog] 运行记录（部分镜头未完成）: {logger.run_dir / 'run.json'}", flush=True)
        raise
    except SystemExit as e:
        logger.finish("failed", str(e))
        print(f"[runlog] 运行记录（失败）: {logger.run_dir / 'run.json'}", flush=True)
        raise
    except KeyboardInterrupt:
        logger.finish("interrupted", "用户中断（Ctrl+C）")
        print(f"[runlog] 运行记录（中断）: {logger.run_dir / 'run.json'}", flush=True)
        raise
    except Exception as e:
        logger.finish("failed", f"{type(e).__name__}: {e}")
        print(f"[runlog] 运行记录（失败）: {logger.run_dir / 'run.json'}", flush=True)
        raise
    else:
        logger.finish("success")
        print(f"[runlog] 运行记录: {logger.run_dir / 'run.json'}", flush=True)


def _run_project_impl(path: Path, out_dir: str | None, timeout: int, i2v: bool,
                      only: list[str] | None, force: bool, retry: int, asr_model: str,
                      asr_device: str, vad: bool, logger: runlog.RunLogger) -> None:
    """一条命令跑完出片段，详见模块说明。

    已通过质检的段落（04_切片视频/shot_XX.mp4 与 03_分镜/qa/shot_XX.asr.json 都在、verdict=pass、
    且听写里的 clip_sha 与片子一致）默认跳过，中断后重跑同一命令即可续跑；--force 重出所选段落。
    运行中产生的 seed、质检结论、静默加强全部记在 <项目>/state.json，不再回写 shots.json；
    seed 取「编译给的 seed，试过则已试最大 seed + 1」，不会用同一个 seed 重出同一条坏片。
    旧片 + 旧听写都在但上次不通过时，先用当前质检算法重判（不耗 GPU），通过就不重出。
    单镜失败（连续不合格 / 首帧缺失 / 没产出）记账后继续下一镜，最后以退出码 5 汇总。
    verdict=unchecked（无台词比对）不算通过，续跑不会跳过。
    """
    if retry < 0:
        raise SystemExit("[run-project] --retry 不能为负数")
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    migrated = _migrate_lines(data)
    if migrated:
        print(f"[run-project] 老项目兼容：已从 subtitle[].text 回填 lines: {migrated}", flush=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    errors, warnings = check_shots(data, i2v, only=only)
    report(errors, warnings, "[run-project]")
    if errors:
        raise SystemExit("[run-project] shots.json 校验未通过，已停止；"
                         "老项目缺 speedup 时请在 shots.json 顶层补 "
                         '"speedup": {"factor": 1.7}（或该项目实际倍率）后重跑')

    project = path.parent.parent
    ctx = _RunContext(
        shots_path=path, project=project,
        out_dir=Path(out_dir).resolve() if out_dir else project / "04_切片视频",
        qa_dir=project / "03_分镜" / "qa", state_path=ledger.path_for(path),
        spec=data["spec"], i2v=i2v, timeout=timeout, retry=retry, force=force,
        asr_model=asr_model, asr_device=asr_device, vad=vad, logger=logger,
    )
    ffmpeg = require_ffmpeg()
    shots = [s for s in data["shots"] if not only or s["id"] in only]
    if not shots:
        raise SystemExit(f"[run-project] --only 没有匹配到任何镜头: {only}")
    for shot in shots:
        if shot.get("visual_check"):
            import frames
            frames.require_native(project, shot)

    book = ledger.load(ctx.state_path, project.name)
    book, moved = ledger.migrate_from_shots(book, data, boost_marker=qa_shot.SILENCE_BOOST)
    if moved:
        ledger.save(ctx.state_path, book)
        print(f"[run-project] 旧 shots.json 的 failed_seeds/revision 已记入 {ctx.state_path.name}: "
              f"{moved}", flush=True)

    failures: dict[str, str] = {}
    for shot in shots:
        if shot.get("broll"):
            try:
                book = _save(ctx, photo_motion.prepare(ctx, shot, book, ffmpeg))
                print(f"[run-project] {shot['id']} 实拍动效已就绪，跳过 H3 和听写", flush=True)
                continue
            except (ValueError, OSError, subprocess.CalledProcessError) as exc:
                err = str(exc)
        else:
            book, err = _generate_shot(ctx, shot, book)
        if err:
            failures = {**failures, shot["id"]: err}
            print(f"[run-project] {shot['id']} 未完成，已记入 state.json，继续下一镜：{err}", flush=True)

    book, speed_failures, fast_rejected = _speed_all(ctx, data, only, set(failures), book, ffmpeg)
    failures = {**failures, **speed_failures}
    if failures:
        detail = "\n".join(f"  - {sid}: {msg}" for sid, msg in failures.items())
        message = (f"[run-project] {len(failures)} 个镜头未完成，其余已完成：\n{detail}\n"
                   f"处理后用 --only {' '.join(failures)} 重跑")
        print(message, flush=True)
        # 只允许明确的变速听写失败触发自动重做。编码、配置和在途任务异常须保留现场。
        raise PartialFailure(message, retry_fast=fast_rejected if set(failures) == set(fast_rejected) else ())
    if visual_review.required(data):
        print("[run-project] 所选镜头已就绪。剪辑前逐镜看画面，H3 镜另需试听原片和变速片。")
        campaign = project.parent.parent
        if (campaign / "campaign_plan.json").is_file():
            print(f'先查看进度  python pipeline/aiv.py status "{campaign}"')
        print(f'若启用自动审阅，无需手动记录。手工复核可用  python pipeline/aiv.py review-shot "{project}" 镜号 结果 --note "复核依据"')
    else:
        print(f"[run-project] 全部完成；生成剪辑计划：python pipeline/edit_plan.py {path}")


def _save(ctx: _RunContext, book: dict) -> dict:
    ledger.save(ctx.state_path, book)
    return book


def _repeated_extra_voice(book: dict, sid: str, key: str) -> bool:
    recent = ledger.h3_of(book, sid).get("attempts", [])[-2:]
    return len(recent) == 2 and all(
        a.get("generation_key") == key and a.get("verdict") == "fail"
        and any("多出人声" in reason for reason in a.get("reasons", []))
        for a in recent
    )


def _generate_shot(ctx: _RunContext, shot: dict, book: dict) -> tuple[dict, str | None]:
    """出一个镜头（含重出）；返回 (新账本, 失败原因或 None)。每次生成后立即落账。"""
    sid = shot["id"]
    h3 = ledger.h3_of(book, sid)
    if h3.get("status") == "downloaded":
        return _recover_download(ctx, shot, book, h3)
    try:
        book, done = _reuse_existing(ctx, shot, book)
    except _ShotError as exc:
        return ledger.load(ctx.state_path, ctx.project.name), str(exc)
    if done:
        return book, None
    # 旧片专用的修补框无法用于新片。提交前停止，保留合格记录和在途任务的 prompt_id。
    if "clip_sha" in (shot.get("subtitle_mask") or {}):
        return book, ("subtitle_mask 已绑定原片，无法重出。请勿使用 --force，核对原片、听写和生成输入。"
                      "确需重出或恢复在途任务时，先在 episode.json 移除该镜的旧 subtitle_mask 并重新编译")
    if shot.get("subtitle_timing"):
        return book, ("subtitle_timing 已绑定变速片，请恢复原片、听写和生成输入。"
                      "确需重出时，先在 episode.json 移除该镜的旧 subtitle_timing 并重新编译")
    key = generation_key(ctx.project, shot, ctx.spec, ctx.i2v)
    tail = long_silent_tail(shot, ctx.spec)
    official = bool(shot.get("h3_prompt"))
    pending = _workflow_path(ctx, sid).with_suffix(".pending.json")

    def pause_reason() -> str | None:
        # 新格式按实际生成输入与两次听写判停，剪辑预演的时间调整不能解除暂停。
        if not (official or tail) or ctx.force or pending.exists() or not _repeated_extra_voice(book, sid, key):
            return None
        detail = "同一 H3 输入连续两次多出人声" if official else f"连续两次多出人声，单句后静默 {tail:.2f}s"
        field = "h3_action 中台词前后的动作" if official else "dialogue_timing"
        return f"{detail}。请在 episode.json 调整 {field}，重新编译后仅重跑该镜"

    if error := pause_reason():
        return _save(ctx, ledger.mark_failed(book, sid, error)), error
    for attempt in range(ctx.retry + 1):
        denied = production_guard.check(ctx.project, book, sid, key)
        if denied:
            return _save(ctx, ledger.mark_failed(book, sid, denied)), denied
        boosted = _uses_boost(book, shot)
        if tail and not boosted and not pending.exists():
            # 已提交任务必须保留原 input_sha，断线续跑时才可复用 prompt_id。
            book = _save(ctx, ledger.set_boost(book, sid))
            boosted = True
            print(f"[run-project] {sid} 单句后静默 {tail:.2f}s，提前加强静默约束", flush=True)
        seed = ledger.next_seed(ledger.h3_of(book, sid), shot["seed"])

        def checkpoint(**info):
            nonlocal book
            book = _save(ctx, ledger.downloaded(book, sid, key, seed=seed, boost=boosted,
                                                run=ctx.logger.run_dir.name, **info))

        try:
            result, input_sha = _render_and_check(replace(ctx, on_download=checkpoint),
                                                   _effective_shot(shot, seed, boosted), attempt)
        except _ShotError as e:
            return _save(ctx, ledger.mark_failed(book, sid, str(e))), str(e)
        if ledger.h3_of(book, sid).get("status") != "downloaded":
            checkpoint(input_sha=input_sha, clip_sha=result.get("clip_sha"), prompt_id=None, generation_sec=None)
        book = ledger.judged(book, sid, result)
        if result["verdict"] == "pass":
            return _save(ctx, ledger.mark_passed(book, sid, seed, result.get("clip_sha"))), None
        if result["verdict"] == "unchecked":
            print(f"[run-project] {sid} 未做台词质检（缺 lines），请人工听一遍；不算通过", flush=True)
            return _save(ctx, ledger.mark_failed(book, sid, "未质检")), "未质检"
        for r in result["reasons"]:
            print(f"[run-project] {sid} 不通过：{r}", flush=True)
        # 即使分两次用 --retry 0 运行，也在第二次失败时明确提示暂停。
        if error := pause_reason():
            return _save(ctx, ledger.mark_failed(book, sid, error)), error
        if attempt < ctx.retry:
            action, boost = _fail_action(result, boosted, official)
            book = ledger.set_boost(book, sid) if boost else book
            print(f"[run-project] {sid} {action}", flush=True)
        _save(ctx, book)
    reasons = "，".join(result.get("reasons") or [])
    error = (f"连续 {ctx.retry + 1} 次质检不合格，{reasons}。请调整 episode.json 后只重跑 {sid}")
    return _save(ctx, ledger.mark_failed(book, sid, error)), error


def _same_decoder(ctx, cached):
    if "asr_profile" in cached:
        return cached["asr_profile"] == qa_shot.profile(ctx.asr_model, ctx.asr_device, ctx.vad)
    # Preserve pre-profile receipts unless the recorded model or VAD disagrees.
    return cached.get("model", ctx.asr_model) == ctx.asr_model and ctx.vad


def _listen(ctx, shot, clip, *, fast=False):
    """Refresh expired ASR, replay a scoring change without decoding again."""
    qa = ctx.qa_dir / (clip.stem + ".asr.json")
    cached = _read_qa(qa) or {}
    if (cached.get("clip_sha") == ledger.file_sha256(clip)
            and "segments" in cached and _same_decoder(ctx, cached)):
        if qa_shot.matches_shot(cached, shot):
            return cached
        if cached["segments"] or shot.get("no_dialogue"):
            updated = {**cached, "no_dialogue": bool(shot.get("no_dialogue"))}
            qa_shot.apply_match_result(updated, _lines_of(shot), updated["segments"])
            qa_shot.save_result(qa, updated)
            return updated
    return qa_shot.run(clip, _lines_of(shot), ctx.qa_dir, ctx.asr_model, make_sheet=not fast,
                       device=ctx.asr_device, vad=ctx.vad, no_dialogue=bool(shot.get("no_dialogue")))


def _recover_download(ctx, shot, book, h3):
    sid = shot["id"]
    clip = ctx.out_dir / f"{sid}.mp4"
    if (not clip.is_file() or ledger.file_sha256(clip) != h3.get("clip_sha")
            or h3["generation_key"] != generation_key(ctx.project, shot, ctx.spec, ctx.i2v)):
        return book, "待听写原片或生成输入已变化，请核对原片与任务后恢复"
    last = h3["attempts"][-1]
    pending = _workflow_path(ctx, sid).with_suffix(".pending.json")
    if pending.exists():
        if not last.get("prompt_id") or (_read_qa(pending) or {}).get("prompt_id") != last["prompt_id"]:
            return book, "另有在途任务，请核对 pending 与账本"
        pending.unlink()
    result = _listen(ctx, shot, clip)
    book = ledger.judged(book, sid, result)
    ctx.logger.record_shot(sid, 0, last["seed"], result, prompt_id=last.get("prompt_id"),
                           note="恢复下载后听写", generation_sec=last.get("generation_sec"))
    if result["verdict"] == "pass":
        return _save(ctx, ledger.mark_passed(book, sid, last["seed"], h3["clip_sha"])), None
    reason = "恢复原片后听写未通过，" + "、".join(result.get("reasons", []))
    return _save(ctx, ledger.mark_failed(book, sid, reason)), reason


def _reuse_existing(ctx: _RunContext, shot: dict, book: dict) -> tuple[dict, bool]:
    """已通过的片子跳过；上次不通过的旧片先按当前算法重判。返回 (新账本, 是否已完成)。"""
    sid = shot["id"]
    clip, qa_file = ctx.out_dir / f"{sid}.mp4", ctx.qa_dir / f"{sid}.asr.json"
    if ctx.force:
        return book, False
    h3 = ledger.h3_of(book, sid)
    key = generation_key(ctx.project, shot, ctx.spec, ctx.i2v)
    if h3.get("status") == "passed" and (not clip.is_file() or h3.get("clip_sha") != ledger.file_sha256(clip)):
        return book, False
    if key and h3.get("status") == "passed" and h3.get("generation_key") != key:
        # Old keys included the text for scoring. Permit a transcript-only change
        # after proving that prompts, frame, seed, spec and clip all still match.
        prior = _read_qa(qa_file) or {}
        original = {**shot, "lines": prior.get("expected") or [],
                    "no_dialogue": bool(prior.get("no_dialogue"))}
        if (prior.get("clip_sha") == h3.get("clip_sha")
                and generation_key(ctx.project, original, ctx.spec, ctx.i2v) == h3.get("generation_key")):
            h3["generation_key"] = key
            book = _save(ctx, ledger.rebind(book, sid, key))
    if not key or h3.get("generation_key") != key:
        return book, False
    cached = _read_qa(qa_file) or {}
    changed_decoder = (clip.is_file() and cached.get("clip_sha") == ledger.file_sha256(clip)
                       and not _same_decoder(ctx, cached))
    if h3.get("status") == "passed" or changed_decoder:
        result = _listen(ctx, shot, clip)
        if result["verdict"] != "pass":
            raise _ShotError(f"{sid} 已有原片重新听写未通过，保留原片，请核对台词及听写配置")
    if qa_shot.accepted(_read_qa(qa_file) or {}, shot, clip):
        reason = "原速听写已通过，复用源片"
        print(f"[run-project] {sid} {reason}", flush=True)
        ctx.logger.record_skip(sid, reason)
        if h3.get("status") != "passed":
            book = _save(ctx, ledger.mark_passed(book, sid, None, ledger.file_sha256(clip)))
        return book, True
    rejudged = _rejudge_cached(clip, qa_file, _lines_of(shot), ctx.qa_dir)
    if not rejudged:
        return book, False
    if rejudged["verdict"] == "pass":
        print(f"[run-project] {sid} 旧片按当前质检算法重判为通过，不重出", flush=True)
        ctx.logger.record_shot(sid, 0, shot["seed"], rejudged, note="旧听写重判通过，未重新生成")
        return _save(ctx, ledger.mark_passed(book, sid, None, ledger.file_sha256(clip))), True
    # 旧片在当前算法下仍不合格：老项目这条片的 seed 可能还没进账本，补记为失败，再按原因决定加不加静默约束
    if int(shot["seed"]) not in ledger.tried_seeds(h3):
        book = ledger.record_attempt(book, sid, seed=shot["seed"], input_sha="",
                                     verdict="fail", reasons=rejudged.get("reasons") or [],
                                     run=ctx.logger.run_dir.name, boost=_uses_boost(book, shot))
    action, boost = _fail_action(rejudged, _uses_boost(book, shot), bool(shot.get("h3_prompt")))
    book = ledger.set_boost(book, sid) if boost else book
    print(f"[run-project] {sid} 旧片重判仍不通过（{'；'.join(rejudged['reasons'])}）；{action}",
          flush=True)
    return _save(ctx, book), False


def _workflow_path(ctx: _RunContext, sid: str) -> Path:
    return ctx.shots_path.parent / f"wf_{'h3_i2v' if ctx.i2v else 'h3_t2v'}_{sid}_api.json"


def _render_and_check(ctx: _RunContext, shot: dict, attempt: int) -> tuple[dict, str]:
    """提交一次 H3 生成并听写质检；返回 (质检结果, 输入指纹)。镜头级问题抛 _ShotError。"""
    if not comfy_status()["ok"]:
        raise SystemExit("[run-project] ComfyUI 服务未启动，先跑 check 确认")
    sid = shot["id"]
    wf = build(shot, ctx.spec, ctx.i2v)
    frame_sha = None
    if ctx.i2v:
        frame = _find_first_frame(ctx.project, shot["first_frame"])
        if frame is None:
            raise _ShotError(f"首帧不存在: {shot['first_frame']}"
                             "（02_素材、02_素材/first_frames 或门店 raw_photos）")
        frame_sha = ledger.file_sha256(frame)
        res = stage(str(frame))
        # 同名文件重复上传时 ComfyUI 可能改名，LoadImage 必须用上传后返回的名字
        wf = set_first_frame(wf, "/".join(p for p in (res.get("subfolder"), res.get("name")) if p))
    input_sha = _input_sha(shot, ctx.spec, frame_sha)
    wf_path = _workflow_path(ctx, sid)
    wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[run-project] {sid} 第 {attempt + 1} 次生成，seed {shot['seed']}", flush=True)
    meta: dict = {"input_sha": ledger.text_sha(input_sha, str(shot["seed"])),
                  "hold_pending": bool(ctx.on_download)}
    started = time.monotonic()
    saved = run_workflow(str(wf_path), str(ctx.out_dir), ctx.timeout, meta=meta)
    elapsed = round(time.monotonic() - started, 3)
    videos = [p for p in saved if p.endswith(".mp4")]
    if not videos:
        raise _ShotError(f"没有产出 mp4: {saved}")
    if len(videos) > 1:
        raise SystemExit(f"[run-project] {sid} 产出多个 mp4，无法确定哪个是正片: {videos}；"
                         "请检查 SaveVideo 节点配置")
    if not Path(videos[0]).is_file() or not Path(videos[0]).stat().st_size:
        raise SystemExit(f"[run-project] {sid} 下载文件为空，保留任务号供恢复")
    clip = ctx.out_dir / f"{sid}.mp4"
    # Keep the previous accepted source even when a later retry fails.
    if clip.is_file() and _qa_passed(ctx.qa_dir / f"{sid}.asr.json", clip):
        archive = ctx.out_dir / "_accepted" / ledger.file_sha256(clip)
        archive.mkdir(parents=True, exist_ok=True)
        if not (archive / clip.name).exists():
            shutil.copy2(clip, archive / clip.name)
            shutil.copy2(ctx.qa_dir / f"{sid}.asr.json", archive / f"{sid}.asr.json")
    os.replace(videos[0], clip)
    clip_sha = ledger.file_sha256(clip)
    if ctx.on_download:
        ctx.on_download(input_sha=input_sha, clip_sha=clip_sha,
                        prompt_id=meta.get("prompt_id"), generation_sec=elapsed)
        wf_path.with_suffix(".pending.json").unlink(missing_ok=True)
    result = qa_shot.run(clip, _lines_of(shot), ctx.qa_dir, ctx.asr_model,
                         device=ctx.asr_device, vad=ctx.vad, no_dialogue=bool(shot.get("no_dialogue")))
    nodes = {v.get("class_type"): v.get("inputs", {}) for v in wf.values()}
    h3 = nodes.get("MiniMaxH3ImageToVideo")
    engine = {"node": "MiniMaxH3ImageToVideo" if h3 else None,
              "model": nodes.get("UNETLoader", {}).get("unet_name"),
              "frames": (h3 or {}).get("length"), "first_frame_sha": frame_sha,
              "workflow_sha": ledger.file_sha256(wf_path), "clip_sha": clip_sha}
    ctx.logger.record_shot(sid, attempt, shot["seed"],
                           {**result, "engine": engine,
                            **{k: meta[k] for k in ("poll_sec", "download_sec") if k in meta}},
                           prompt_id=meta.get("prompt_id"), generation_sec=elapsed)
    for s in result["segments"]:
        print(f"[run-project]   {s['start']:.2f}–{s['end']:.2f}  {s['text']}", flush=True)
    return result, input_sha


def _speed_all(ctx: _RunContext, data: dict, only: list[str] | None, skip: set[str],
               book: dict, ffmpeg: str) -> tuple[dict, dict[str, str], list[str]]:
    """整体变速：编号跟随 shots.json 的镜头顺序；变速后再听写一次，作为字幕时间依据。

    --only 时只刷新所选镜头；出片失败的镜头跳过；fast 段对应的源片哈希和倍率都没变、
    且听写通过时跳过（续跑不重复编码）。返回 (新账本, 失败原因, 变速听写退回镜头)。
    """
    fast_dir = ctx.out_dir / "fast"
    fast_dir.mkdir(parents=True, exist_ok=True)
    factor = data["speedup"]["factor"]
    missing: dict[str, str] = {}
    fast_rejected = []
    for i, shot in enumerate(data["shots"], 1):
        sid = shot["id"]
        if shot.get("broll") or (only and sid not in only) or sid in skip:
            continue
        clip = ctx.out_dir / f"{sid}.mp4"
        if not clip.is_file():
            missing = {**missing, sid: f"缺少 {clip.name}，无法变速；用 --only {sid} 生成后重跑"}
            continue
        dst = fast_dir / (shot_spec.fast_stem(shot, i) + ".mp4")
        src_sha = ledger.file_sha256(clip)
        mask = shot.get("subtitle_mask")
        fresh = ledger.speed_fresh(book, sid, factor, src_sha, mask)
        speed = book["shots"].get(sid, {}).get("speed", {})
        fresh = (fresh and speed.get("dst") == dst.name and dst.is_file()
                 and speed.get("dst_sha") == ledger.file_sha256(dst))
        timing = shot.get("subtitle_timing")
        if timing and (not fresh or timing.get("fast_sha") != speed["dst_sha"]):
            missing[sid] = (f"{dst.name} 与已校时版本或变速设置不符，请恢复原文件和设置。"
                            "确需重新变速时，先在 episode.json 移除旧 subtitle_timing 并重新编译")
            continue
        if not ctx.force and fresh:
            result = _listen(ctx, shot, dst, fast=True)
            if result["verdict"] != "pass":
                missing[sid] = "变速后听写未通过，请复听或 recheck"
                if result["verdict"] == "fail":
                    fast_rejected.append(sid)
                book = _save(ctx, ledger.record_speed(book, sid, factor=factor, src_sha=src_sha,
                            dst=dst.name, dst_sha=speed["dst_sha"], asr=result["verdict"], subtitle_mask=mask))
                continue
            print(f"[run-project] {dst.name} 已变速且听写通过，跳过", flush=True)
            ctx.logger.record_speedup(sid, dst.name, factor, skipped=True)
            if speed.get("asr") != "pass":
                book = _save(ctx, ledger.record_speed(book, sid, factor=factor, src_sha=src_sha,
                                                      dst=dst.name, dst_sha=speed["dst_sha"], asr="pass",
                                                      subtitle_mask=mask))
            continue
        # 校时绑定到具体文件。只有听写过期时直接重验，避免重新编码改变哈希。
        started = time.monotonic()
        if not timing:
            try:
                speed_up(clip, dst, factor, ffmpeg, subtitle_mask=mask)
            except (ValueError, subprocess.CalledProcessError) as exc:
                missing[sid] = f"变速失败：{exc}"
                continue
        encode_sec = round(time.monotonic() - started, 3)
        book = _save(ctx, ledger.record_speed(book, sid, factor=factor, src_sha=src_sha,
                    dst=dst.name, dst_sha=ledger.file_sha256(dst), asr="pending", subtitle_mask=mask))
        fast_result = qa_shot.run(dst, _lines_of(shot), ctx.qa_dir, ctx.asr_model, make_sheet=False,
                                  device=ctx.asr_device, vad=ctx.vad, no_dialogue=bool(shot.get("no_dialogue")))
        ctx.logger.record_speedup(sid, dst.name, factor, {**fast_result, "encode_sec": encode_sec})
        book = _save(ctx, ledger.record_speed(book, sid, factor=factor, src_sha=src_sha,
                                              dst=dst.name, dst_sha=ledger.file_sha256(dst), asr=fast_result["verdict"],
                                              subtitle_mask=mask))
        if fast_result["verdict"] != "pass":
            missing[sid] = "变速后质检未通过：" + "，".join(fast_result.get("reasons", []))
            if fast_result["verdict"] == "fail":
                fast_rejected.append(sid)
        print(f"[run-project] 已变速并听写 {dst}", flush=True)
    return book, missing, fast_rejected


def main():
    ap = argparse.ArgumentParser(description="ComfyUI <-> 剪映 打通层")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("check", help="两端连通性自检")
    sub.add_parser("status", help="ComfyUI 服务状态")
    st = sub.add_parser("stage", help="上传素材到 ComfyUI input/")
    st.add_argument("file")
    rn = sub.add_parser("run", help="提交 API 工作流并取回产物")
    rn.add_argument("workflow")
    rn.add_argument("--out", default=str(Path(__file__).parent / "output"))
    rn.add_argument("--timeout", type=int, default=5400)
    rp = sub.add_parser("run-project", help="一条命令跑完出片段（出片/质检/变速）")
    rp.add_argument("shots", help="shots.json 路径（唯一数据源）")
    rp.add_argument("--out", default=None, help="产物目录，默认 <项目>/04_切片视频")
    rp.add_argument("--i2v", action="store_true", help="以 first_frame 作首帧（图生视频）")
    rp.add_argument("--only", nargs="*", default=None, help="只处理这些镜头 id")
    rp.add_argument("--force", action="store_true", help="重出已通过质检的所选镜头")
    rp.add_argument("--retry", type=int, default=1, help="质检不合格时最多重出次数")
    rp.add_argument("--timeout", type=int, default=5400)
    rp.add_argument("--asr-model", default=qa_shot.DEFAULT_MODEL, help="faster-whisper 模型，默认 small")
    rp.add_argument("--asr-device", default=None, choices=["auto", "cuda", "cpu"],
                    help="听写设备；默认 cpu（两台 Windows 出片后都避免抢显存），可用 AIVIDEO_ASR_DEVICE 覆盖")
    rp.add_argument("--no-vad", action="store_true", help="关闭 VAD 静默过滤（对照误杀时用）")
    args = ap.parse_args()

    if args.cmd == "check":
        sys.exit(check())
    elif args.cmd == "status":
        print(json.dumps(comfy_status(), ensure_ascii=False, indent=2))
    elif args.cmd == "stage":
        print(json.dumps(stage(args.file), ensure_ascii=False, indent=2))
    elif args.cmd == "run":
        if not comfy_status()["ok"]:
            raise SystemExit("[run] ComfyUI 服务未启动，先跑 check 确认")
        run_workflow(args.workflow, args.out, args.timeout)
    elif args.cmd == "run-project":
        run_project(args.shots, args.out, args.timeout, args.i2v, args.only,
                    args.force, args.retry, args.asr_model,
                    args.asr_device or default_asr_device(),
                    not args.no_vad)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
