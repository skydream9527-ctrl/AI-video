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
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib import error, parse, request

from ffmpeg_path import find_ffmpeg, require_ffmpeg  # noqa: F401  保留 bridge.find_ffmpeg 兼容旧调用

from build_workflows import build
from check_shots import check as check_shots, report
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
    try:
        with request.urlopen(req, timeout=15) as r:
            submitted = json.loads(r.read().decode("utf-8"))
    except error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:800]
        raise SystemExit(f"[run] 工作流被拒绝（{e.code}）：{detail}")
    prompt_id = submitted.get("prompt_id")
    if not prompt_id:
        raise SystemExit(f"[run] 提交成功但无 prompt_id: {submitted}")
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
    if status not in ("success", "completed") and not history.get("outputs"):
        print(json.dumps(history.get("status", {}), ensure_ascii=False, indent=2))
        raise SystemExit("[run] 任务未成功，未下载产物")

    outdir = Path(out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    saved = []
    for node_out in (history.get("outputs") or {}).values():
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
                dest = outdir / filename
                if dest.exists():
                    print(f"[run] 警告: 同名产物已存在，覆盖 {dest}", flush=True)
                dest.write_bytes(data)
                saved.append(str(dest))
                print(f"[run] 产物: {dest} ({len(data)} bytes)", flush=True)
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


def check() -> int:
    print("=" * 62)
    print("ComfyUI <-> 剪映 打通自检")
    print("=" * 62)

    gpu = gpu_info()
    print("\n[0] 本机")
    print(f"    GPU {gpu.get('name') or '未检测到'}  显存 {gpu.get('vram_gb') or '?'} GB")
    print(f"    听写默认设备 {default_asr_device()}（可用 --asr-device 或 AIVIDEO_ASR_DEVICE 覆盖）")
    print("    12GB / 24GB 都要安装 AIVideoH3MemoryBridge，出片必须串行")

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
            if bridge_node:
                print("    自定义节点 AIVideoH3MemoryBridge 已加载")
            else:
                print("    缺少 AIVideoH3MemoryBridge：把 pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py")
                print("    复制到 ComfyUI custom_nodes/ 后重启服务")
        except Exception:
            bridge_node = False
            print("    缺少 AIVideoH3MemoryBridge：把 pipeline/comfyui_nodes/ai_video_h3_memory_bridge.py")
            print("    复制到 ComfyUI custom_nodes/ 后重启服务")
    else:
        print(f"    离线：{c['error']}")
        print("    → 启动 ComfyUI 后端服务（不是只开 Desktop 外壳），端口默认 8188")

    j = jianying_status()
    print("\n[2] 剪映 MCP runtime")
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
    print("\n[5] 本地预拼 / 质检依赖")
    print(f"    ffmpeg: {ff or '未找到（预拼与字幕烧录需要）'}")

    ready = c["ok"] and bool(j.get("ok")) and bool(ff) and bridge_node is not False
    print("\n" + "=" * 62)
    if ready:
        print("结论：ComfyUI + 剪映 runtime + ffmpeg 均就绪，可以出片 / 剪辑")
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


def _fail_action(result: dict, shot: dict) -> str:
    """按质检失败原因决定重出策略：多出人声先强化静默约束，缺句/含混换 seed 即可。"""
    if result.get("extra"):
        if qa_shot.SILENCE_BOOST not in shot["audio_prompt"]:
            shot["audio_prompt"] = shot["audio_prompt"].rstrip() + "\n" + qa_shot.SILENCE_BOOST
            return "多出人声 → 已在 audio_prompt 追加静默强约束并换 seed"
        return "多出人声（静默约束已加强仍复现）→ 换 seed；若再失败请人工改台词节奏"
    return "缺句/含混 → 换 seed 重出"


def _skip_failed_seeds(shot: dict) -> int | None:
    """当前 seed 已质检不合格过就顺延到没失败过的 seed（同 seed 同输入必然出同一条片）。返回被跳过的 seed。"""
    failed = set(shot.get("failed_seeds") or [])
    if shot["seed"] not in failed:
        return None
    skipped = shot["seed"]
    while shot["seed"] in failed:
        shot["seed"] += 1
    return skipped


def _mark_failed_seed(shot: dict, seed: int) -> None:
    failed = [int(x) for x in shot.get("failed_seeds") or []]
    if seed not in failed:
        shot["failed_seeds"] = failed + [seed]


def _rejudge_cached(clip: Path, qa_file: Path, lines: list[str], qa_dir: Path) -> dict | None:
    """旧片 + 旧听写都在且上次判不通过时，用当前匹配算法重判（不重新听写/生成）。

    004 复盘：3 次「多出人声」不通过按现算法全部是通过，白白重出约 22 分钟 GPU。
    听写早于片子（中断在替换片子与质检之间）时不重判，返回 None。
    """
    if not (clip.is_file() and qa_file.is_file()):
        return None
    if qa_file.stat().st_mtime < clip.stat().st_mtime:
        return None
    try:
        cached = json.loads(qa_file.read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    if cached.get("verdict") != "fail" or "segments" not in cached:
        return None
    result, _ = qa_shot.replay(qa_file, lines, qa_dir)
    return result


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
    except SystemExit as e:
        logger.finish("failed", str(e))
        print(f"[runlog] 运行记录（失败）: {logger.run_dir / 'run.json'}", flush=True)
        raise
    except Exception as e:
        logger.finish("failed", f"{type(e).__name__}: {e}")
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

    已通过质检的段落（04_切片视频/shot_XX.mp4 与 03_分镜/qa/shot_XX.asr.json 都在且 verdict=pass）
    默认跳过，中断后重跑同一命令即可续跑；--force 重出所选段落。重出时采用的新 seed 会写回 shots.json，
    判不合格的 seed 记入 failed_seeds，续跑时自动顺延，不会再用同一个 seed 重出同一条坏片。
    旧片 + 旧听写都在但上次不通过时，先用当前质检算法重判（不耗 GPU），通过就不重出。
    verdict=unchecked（无台词比对）不算通过，续跑不会跳过。
    """
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    migrated = _migrate_lines(data)
    if migrated:
        print(f"[run-project] 老项目兼容：已从 subtitle[].text 回填 lines: {migrated}", flush=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    errors, warnings = check_shots(data, i2v)
    report(errors, warnings, "[run-project]")
    if errors:
        raise SystemExit("[run-project] shots.json 校验未通过，已停止；"
                         "老项目缺 speedup 时请在 shots.json 顶层补 "
                         '"speedup": {"factor": 1.7}（或该项目实际倍率）后重跑')

    project = path.parent.parent
    out_dir = Path(out_dir).resolve() if out_dir else project / "04_切片视频"
    qa_dir = project / "03_分镜" / "qa"
    assets = project / "02_素材"
    ffmpeg = require_ffmpeg()
    if not comfy_status()["ok"]:
        raise SystemExit("[run-project] ComfyUI 服务未启动，先跑 check 确认")

    shots = [s for s in data["shots"] if not only or s["id"] in only]
    if not shots:
        raise SystemExit(f"[run-project] --only 没有匹配到任何镜头: {only}")

    def save_shots() -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def lines_of(shot: dict) -> list[str]:
        return [str(x) for x in shot.get("lines") or []]

    def qa_passed(qa_file: Path) -> bool:
        if not qa_file.is_file():
            return False
        try:
            return json.loads(qa_file.read_text(encoding="utf-8-sig")).get("verdict") == "pass"
        except Exception:
            return False

    for shot in shots:
        sid = shot["id"]
        clip = out_dir / f"{sid}.mp4"
        qa_file = qa_dir / f"{sid}.asr.json"
        if not force and clip.is_file() and qa_passed(qa_file):
            print(f"[run-project] {sid} 已通过质检，跳过（--force 可重出）", flush=True)
            logger.record_skip(sid, "已通过质检，跳过")
            continue
        rejudged = None if force else _rejudge_cached(clip, qa_file, lines_of(shot), qa_dir)
        if rejudged and rejudged["verdict"] == "pass":
            print(f"[run-project] {sid} 旧片按当前质检算法重判为通过，不重出", flush=True)
            logger.record_shot(sid, 0, shot["seed"], rejudged, note="旧听写重判通过，未重新生成")
            continue
        if rejudged:
            # 旧片在当前算法下仍不合格：记下坏 seed，并按失败原因先调整提示词
            _mark_failed_seed(shot, shot["seed"])
            print(f"[run-project] {sid} 旧片重判仍不通过（{'；'.join(rejudged['reasons'])}）；"
                  f"{_fail_action(rejudged, shot)}", flush=True)
            save_shots()
        for attempt in range(retry + 1):
            if attempt:
                action = _fail_action(result, shot)
                shot["seed"] += 1
                note = f"质检不合格，第 {attempt} 次重出（{action}），seed 改为 {shot['seed']}"
                shot["revision"] = f"{shot['revision']}；{note}" if shot.get("revision") else note
                save_shots()
                print(f"[run-project] {sid} {action}", flush=True)
            skipped_seed = _skip_failed_seeds(shot)
            if skipped_seed is not None:
                print(f"[run-project] {sid} seed {skipped_seed} 已判不合格过，顺延到 {shot['seed']}", flush=True)
                save_shots()
            wf = build(shot, data["spec"], i2v)
            if i2v:
                frame_candidates = [
                    assets / "first_frames" / shot["first_frame"],
                    assets / shot["first_frame"],
                    assets / "raw" / shot["first_frame"],
                ]
                for anc in project.parents:
                    if (anc / "raw_photos").is_dir():
                        frame_candidates.append(anc / "raw_photos" / shot["first_frame"])
                    if (anc / "shared_assets").is_dir():
                        frame_candidates.append(anc / "shared_assets" / shot["first_frame"])
                        break
                frame = next((p for p in frame_candidates if p.is_file()), None)
                if frame is None:
                    raise SystemExit(f"[run-project] 首帧不存在: {shot['first_frame']}（02_素材、02_素材/first_frames 或门店 raw_photos）")
                res = stage(str(frame))
                # 同名文件重复上传时 ComfyUI 可能改名，LoadImage 必须用上传后返回的名字
                wf["16"]["inputs"]["image"] = "/".join(p for p in (res.get("subfolder"), res.get("name")) if p)
            wf_path = path.parent / f"wf_{'h3_i2v' if i2v else 'h3_t2v'}_{sid}_api.json"
            wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[run-project] {sid} 第 {attempt + 1} 次生成，seed {shot['seed']}", flush=True)
            meta: dict = {}
            saved = run_workflow(str(wf_path), str(out_dir), timeout, meta=meta)
            videos = [p for p in saved if p.endswith(".mp4")]
            if not videos:
                raise SystemExit(f"[run-project] {sid} 没有产出 mp4: {saved}")
            if len(videos) > 1:
                raise SystemExit(f"[run-project] {sid} 产出多个 mp4，无法确定哪个是正片: {videos}；"
                                 "请检查 SaveVideo 节点配置")
            os.replace(videos[0], clip)
            result = qa_shot.run(clip, lines_of(shot), qa_dir, asr_model,
                                 device=asr_device, vad=vad)
            logger.record_shot(sid, attempt, shot["seed"], result,
                               prompt_id=meta.get("prompt_id"))
            for s in result["segments"]:
                print(f"[run-project]   {s['start']:.2f}–{s['end']:.2f}  {s['text']}", flush=True)
            if result["verdict"] == "pass":
                break
            if result["verdict"] == "fail":
                _mark_failed_seed(shot, shot["seed"])
                save_shots()
            if result["verdict"] == "unchecked":
                print(f"[run-project] {sid} 未做台词质检（缺 lines），请人工听一遍；不算通过", flush=True)
                break
            for r in result["reasons"]:
                print(f"[run-project] {sid} 不通过：{r}", flush=True)
        else:
            raise SystemExit(f"[run-project] {sid} 连续 {retry + 1} 次质检不合格，已停止；"
                             f"调整提示词后用 --only {sid} 重跑")

    # 整体变速：编号跟随 shots.json 的镜头顺序；变速后再听写一次，作为字幕时间依据。
    # --only 时只刷新所选镜头的 fast 段；fast 段已存在、听写通过且比源片新时跳过（续跑不重复编码）。
    fast_dir = out_dir / "fast"
    fast_dir.mkdir(parents=True, exist_ok=True)
    factor = data["speedup"]["factor"]
    for i, shot in enumerate(data["shots"], 1):
        sid = shot["id"]
        if only and sid not in only:
            continue
        clip = out_dir / f"{sid}.mp4"
        if not clip.is_file():
            raise SystemExit(f"[run-project] 缺少 {clip}，无法完成变速；用 --only {sid} 生成后重跑")
        dst = fast_dir / f"fast_{i:02d}.mp4"
        fast_qa = qa_dir / f"fast_{i:02d}.asr.json"
        if (not force and dst.is_file() and qa_passed(fast_qa)
                and dst.stat().st_mtime >= clip.stat().st_mtime):
            print(f"[run-project] {dst.name} 已变速且听写通过，跳过", flush=True)
            logger.record_speedup(sid, dst.name, factor, skipped=True)
            continue
        speed_up(clip, dst, factor, ffmpeg)
        fast_result = qa_shot.run(dst, lines_of(shot), qa_dir, asr_model, make_sheet=False,
                                  device=asr_device, vad=vad)
        logger.record_speedup(sid, dst.name, factor, fast_result)
        print(f"[run-project] 已变速并听写 {dst}", flush=True)
    print(f"[run-project] 全部完成；生成剪映需求：python pipeline/edit_plan.py {path}")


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
    rp.add_argument("--asr-model", default="medium", help="faster-whisper 模型，默认 medium")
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
