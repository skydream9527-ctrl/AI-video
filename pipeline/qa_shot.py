#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐段质检：用 ASR 听写片段音频，与 shots.json 台词比对，并抽帧拼成总览图。

H3 会「加戏」（两句台词之间多出含混人声）或吞字，抽帧看不出来，必须逐段听写。
本脚本只听写与比对，不生成、不改台词；字幕仍由剪映出，这里得到的时间供 edit_plan.py 使用。

用法：
  python pipeline/qa_shot.py <clip.mp4> --shots <shots.json> --shot shot_01 [--out DIR] [--asr-model medium]
产物（默认 <项目>/03_分镜/qa/）：
  <clip 名>.asr.json    听写片段、逐句比对结果、verdict（pass/fail/unchecked）及原因
  <clip 名>_sheet.png   等间隔抽帧拼图（口型同步需要目视确认）
退出码：0 通过或未质检（verdict=unchecked，续跑不认作通过）；1 不通过或参数/环境错误。

依赖：faster-whisper（见 requirements.txt），模型首次使用时自动下载。
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

from ffmpeg_path import probe_duration, require_ffmpeg

MATCH_THRESHOLD = 0.5      # 台词与听写片段的相似度下限
EXTRA_CHARS = 3            # 未被任何台词覆盖的字数达到该值即判为多出人声
ASR_PROMPT = "以下是普通话的句子，使用简体中文。"
SILENCE_BOOST = (
    "ABSOLUTE COMPLETE SILENCE between and after the spoken lines. "
    "No mumbling, no gibberish, no extra words, no third voice, no whispering."
)

_MODELS: dict = {}


def normalize(text: str) -> str:
    """只保留汉字、字母、数字并转小写，去掉标点与空白后再比对。"""
    return re.sub(r"[^\w]", "", str(text)).lower()


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def load_asr(model_name: str, device: str = "auto"):
    """加载 faster-whisper 模型并缓存。

    device=auto 自动选 CUDA/CPU；与 ComfyUI 抢显存时用 --asr-device cpu 显式退回 CPU。
    CUDA 初始化失败（显存不足/驱动问题）时自动降级 CPU，不让质检卡死出片流程。
    """
    key = (model_name, device)
    if key not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise SystemExit(
                "[qa] 未安装 faster-whisper，无法听写质检：pip install -r requirements.txt"
            )
        try:
            _MODELS[key] = WhisperModel(model_name, device=device)
        except Exception as e:
            if device == "cpu":
                raise
            print(f"[qa] {device} 设备加载失败（{e}），降级 CPU 重试", flush=True)
            _MODELS[key] = WhisperModel(model_name, device="cpu")
    return _MODELS[key]


def transcribe(clip: Path, model_name: str = "medium", device: str = "auto",
               vad: bool = True) -> list[dict]:
    """听写整段音频，返回 [{start, end, text}]（秒）。

    vad=True 用 silero VAD 跳过静默段（H3 片段大量纯静默），提速并减少静默段幻觉碎句；
    若实测发现 VAD 误杀轻声尾字，用 --no-vad 关闭对照。
    """
    model = load_asr(model_name, device)
    segments, _ = model.transcribe(
        str(clip), language="zh", beam_size=5, vad_filter=vad,
        condition_on_previous_text=False, initial_prompt=ASR_PROMPT,
    )
    return [
        {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
        for s in segments
    ]


def match_lines(lines: list[str], segments: list[dict]) -> dict:
    """把每句台词对到听写片段上，并找出没有被台词覆盖的多出人声。

    一句台词匹配相似度最高的片段；一个片段可能同时包含几句台词（听写把短句合并了），
    这时按字数比例在该片段内切分时间。
    """
    norm_segs = [normalize(s["text"]) for s in segments]
    matches: list[dict] = []
    owners: dict[int, list[int]] = {}
    # 时序约束：后一句只能匹配不早于前一句的片段（容差 0.5s 吸收 ASR 边界抖动），
    # 防止两句相似短台词抢同一片段导致字幕时间挤叠 + 另一片段误判「多出人声」
    min_start = -1e9
    for line in lines:
        norm_line = normalize(line)
        best = None
        for idx, norm_seg in enumerate(norm_segs):
            if not norm_seg or segments[idx]["start"] < min_start - 0.5:
                continue
            sim = 1.0 if norm_line and norm_line in norm_seg else similarity(norm_line, norm_seg)
            if sim >= MATCH_THRESHOLD and (best is None or sim > best[0]):
                best = (sim, idx)
        if best is None:
            matches.append({"line": line, "matched": False})
            continue
        sim, idx = best
        # 一个片段最多被相邻两句认领（听写合并短句的正常情形）；再多说明匹配可疑
        if len(owners.get(idx, [])) >= 2:
            matches.append({"line": line, "matched": False})
            continue
        min_start = segments[idx]["start"]
        owners.setdefault(idx, []).append(len(matches))
        matches.append({"line": line, "matched": True, "similarity": round(sim, 3), "segment": idx})

    for idx, idxs in owners.items():
        seg = segments[idx]
        sizes = [max(1, len(normalize(matches[i]["line"]))) for i in idxs]
        t, span, total = seg["start"], seg["end"] - seg["start"], sum(sizes)
        for i, size in zip(idxs, sizes):
            matches[i]["start"] = round(t, 3)
            t += span * size / total
            matches[i]["end"] = round(t, 3)

    extra = []
    for idx, (seg, norm_seg) in enumerate(zip(segments, norm_segs)):
        covered = [False] * len(norm_seg)
        for i in owners.get(idx, []):
            matcher = difflib.SequenceMatcher(None, normalize(matches[i]["line"]), norm_seg)
            for _, b, size in matcher.get_matching_blocks():
                for k in range(b, b + size):
                    covered[k] = True
        if len(norm_seg) - sum(covered) >= EXTRA_CHARS:
            extra.append({"start": seg["start"], "end": seg["end"], "text": seg["text"]})
    return {"matches": matches, "extra": extra}


def sheet(ffmpeg: str, clip: Path, duration: float, out_png: Path) -> None:
    """按时长等间隔抽帧（每秒约 1 帧，至少 3 帧），拼成每行 3 格的总览图。"""
    n = max(3, math.ceil(duration))
    subprocess.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(clip),
        "-vf", f"fps={n / duration:.4f},scale=270:-2,tile=3x{math.ceil(n / 3)}",
        "-frames:v", "1", str(out_png),
    ], check=True)


# 抽帧小图进 git 的压缩尝试序列：逐步降分辨率与质量，直到 ≤ SHEET_JPG_MAX_BYTES
SHEET_JPG_MAX_BYTES = 280 * 1024
SHEET_JPG_ATTEMPTS = ((1.0, 4), (0.75, 4), (0.5, 5), (0.5, 7))


def export_sheet_jpg(ffmpeg: str, png_path: Path, max_bytes: int = SHEET_JPG_MAX_BYTES) -> Path | None:
    """把通过版抽帧拼图压成 ≤280KB 的 jpg（与 png 同目录同名），供 git 同步、Mac 端看图 Review。

    只在 verdict=pass 时调用；fail 段的拼图仍只留 png（过程稿，不进 git）。
    """
    jpg_path = png_path.with_suffix(".jpg")
    for scale, q in SHEET_JPG_ATTEMPTS:
        subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(png_path),
            "-vf", f"scale=iw*{scale}:-2", "-q:v", str(q), "-frames:v", "1", str(jpg_path),
        ], check=True)
        if jpg_path.is_file() and jpg_path.stat().st_size <= max_bytes:
            return jpg_path
    return jpg_path if jpg_path.is_file() else None


def run(clip: Path, lines: list[str], out_dir: Path, model_name: str = "medium",
        make_sheet: bool = True, device: str = "auto", vad: bool = True) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    segments = transcribe(clip, model_name, device, vad)
    result: dict = {
        "clip": str(clip), "model": model_name, "expected": lines, "segments": segments,
    }
    reasons = []
    if lines:
        m = match_lines(lines, segments)
        result["matches"] = m["matches"]
        result["extra"] = m["extra"]
        reasons += [f"缺句或含混：「{x['line']}」没有对上听写结果" for x in m["matches"] if not x["matched"]]
        reasons += [f"多出人声：{x['start']:.2f}–{x['end']:.2f}s「{x['text']}」" for x in m["extra"]]
        # pass / fail；无 lines 时为 unchecked——「没检查」不等于「已通过」，续跑不认 unchecked
        verdict = "pass" if not reasons else "fail"
    else:
        result["note"] = "shots.json 没有给该镜头写 lines，未做台词比对，请人工听一遍"
        verdict = "unchecked"

    ffmpeg = require_ffmpeg()
    duration = probe_duration(ffmpeg, clip)
    result["duration"] = round(duration, 3)
    result["verdict"] = verdict
    result["reasons"] = reasons
    if make_sheet:
        png = out_dir / f"{clip.stem}_sheet.png"
        sheet(ffmpeg, clip, duration, png)
        if verdict == "pass":
            # 通过版额外导出压缩 jpg 进 git（.gitignore 只放行 *_sheet.jpg），Mac 端可直接看图
            export_sheet_jpg(ffmpeg, png)
    out = out_dir / f"{clip.stem}.asr.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="逐段 ASR 听写质检")
    ap.add_argument("clip", help="要质检的片段 mp4")
    ap.add_argument("--shots", required=True, help="shots.json 路径（台词来源）")
    ap.add_argument("--shot", required=True, help="镜头 id，如 shot_01")
    ap.add_argument("--out", default=None, help="产物目录，默认 <项目>/03_分镜/qa")
    ap.add_argument("--asr-model", default="medium", help="faster-whisper 模型，默认 medium")
    ap.add_argument("--asr-device", default="auto", choices=["auto", "cuda", "cpu"],
                    help="听写设备；与 ComfyUI 抢显存时用 cpu")
    ap.add_argument("--no-vad", action="store_true", help="关闭 VAD 静默过滤（对照误杀时用）")
    ap.add_argument("--no-sheet", action="store_true", help="不生成抽帧拼图")
    a = ap.parse_args()

    shots_path = Path(a.shots).resolve()
    clip = Path(a.clip).resolve()
    if not clip.is_file():
        raise SystemExit(f"[qa] 片段不存在: {clip}")
    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    shot = next((s for s in data["shots"] if s["id"] == a.shot), None)
    if shot is None:
        raise SystemExit(f"[qa] shots.json 中找不到镜头 {a.shot}")
    out_dir = Path(a.out).resolve() if a.out else shots_path.parent.parent / "03_分镜" / "qa"

    print(f"[qa] 听写 {clip.name}（模型 {a.asr_model}，首次使用会下载模型）", flush=True)
    result = run(clip, [str(x) for x in shot.get("lines") or []], out_dir, a.asr_model,
                 not a.no_sheet, a.asr_device, not a.no_vad)
    for s in result["segments"]:
        print(f"[qa]   {s['start']:.2f}–{s['end']:.2f}  {s['text']}")
    out = out_dir / f"{clip.stem}.asr.json"
    if result["verdict"] == "unchecked":
        print(f"[qa] 未质检（不算通过）：{result['note']} -> {out}")
    elif result["verdict"] == "pass":
        print(f"[qa] 通过：{len(result['matches'])} 句台词齐全，无多出人声 -> {out}")
    else:
        for r in result["reasons"]:
            print(f"[qa] 不通过：{r}")
        print(f"[qa] 不通过，详见 {out}；换 seed 或加强静默约束后只重出该段")
        sys.exit(1)


if __name__ == "__main__":
    main()
