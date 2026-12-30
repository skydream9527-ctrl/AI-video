#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐段质检：用 ASR 听写片段音频，与 shots.json 台词比对，并抽帧拼成总览图。

H3 会「加戏」（两句台词之间多出含混人声）或吞字，抽帧看不出来，必须逐段听写。
本脚本只听写与比对，不生成、不改台词；字幕仍由剪映出，这里得到的时间供 edit_plan.py 使用。

用法：
  python pipeline/qa_shot.py <clip.mp4> --shots <shots.json> --shot shot_01 [--out DIR] [--asr-model small]
产物（默认 <项目>/03_分镜/qa/）：
  <clip 名>.asr.json    听写片段、逐句比对结果、verdict（pass/fail/unchecked）及原因、
                       clip_sha（片子内容哈希，续跑据此判断听写是不是这条片的）
  <clip 名>_sheet.png   等间隔抽帧拼图（口型同步需要目视确认）
退出码：0 通过或未质检（verdict=unchecked，续跑不认作通过）；1 不通过或参数/环境错误。

依赖：faster-whisper（见 requirements.txt），模型首次使用时自动下载。
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid
from importlib import metadata
from pathlib import Path, PureWindowsPath

from ffmpeg_path import probe_duration, require_ffmpeg
from machine_profile import default_asr_device
from state import file_sha256

MATCH_THRESHOLD = 0.5      # 台词与听写片段的相似度下限
EXTRA_CHARS = 3            # 未被任何台词覆盖的字数达到该值即判为多出人声
ASR_PROMPT = "以下是普通话的句子，使用简体中文。"
SILENCE_BOOST = (
    "ABSOLUTE COMPLETE SILENCE between and after the spoken lines. "
    "No mumbling, no gibberish, no extra words, no third voice, no whispering."
)

_MODELS: dict = {}
DEFAULT_MODEL = "small"


def profile(model, device, vad, *, words=True, precision=None):
    try:
        version = metadata.version("faster-whisper")
    except metadata.PackageNotFoundError:
        version = "unknown"
    return {"model": model, "device": device, "vad": vad, "language": "zh",
            "compute_type": precision or ("int8" if device == "cpu" else "default"),
            "word_timestamps": words, "engine": version, "decoder": 1}


def save_result(path, result):
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def normalize(text: str) -> str:
    """只保留汉字、字母、数字并转小写，去掉标点与空白后再比对。"""
    return re.sub(r"[^\w]", "", str(text)).lower()


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def load_asr(model_name: str, device: str = "auto", compute_type="default"):
    """加载 faster-whisper 模型并缓存。

    默认由调用方传入 cpu（见 machine_profile.default_asr_device）；也可显式 auto/cuda。
    CUDA 初始化失败（显存不足/驱动问题）时自动降级 CPU，不让质检卡死出片流程。
    """
    key = (model_name, device, compute_type)
    if key not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise SystemExit(
                "[qa] 未安装 faster-whisper，无法听写质检：pip install -r requirements.txt"
            )
        _MODELS[key] = WhisperModel(model_name, device=device, compute_type=compute_type)
    return _MODELS[key]


def transcribe(clip: Path, model_name: str = DEFAULT_MODEL, device: str = "auto",
               vad: bool = True, *, settings=None, actual=None) -> list[dict]:
    """听写整段音频，返回 [{start, end, text}]（秒）。

    vad=True 用 silero VAD 跳过静默段（H3 片段大量纯静默），提速并减少静默段幻觉碎句；
    若实测发现 VAD 误杀轻声尾字，用 --no-vad 关闭对照。
    CUDA 推理阶段失败（缺 cublas、显存被 H3 占满）时降级 CPU 再听写一次。
    """
    settings = settings or profile(model_name, device, vad)

    def _run(dev: str):
        precision = settings["compute_type"] if dev == device else "int8"
        model = load_asr(model_name, dev, precision)
        backend = getattr(model, "model", None)
        if actual is not None:
            actual.update(device=getattr(backend, "device", dev),
                          compute_type=getattr(backend, "compute_type", precision))
        segments, _ = model.transcribe(
            str(clip), language="zh", beam_size=5, vad_filter=vad,
            condition_on_previous_text=False, initial_prompt=ASR_PROMPT,
            word_timestamps=settings["word_timestamps"],
        )
        rows = []
        for s in segments:
            row = {"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
            if getattr(s, "words", None):
                row["words"] = [{"start": w.start, "end": w.end, "word": w.word}
                                for w in s.words]
            rows.append(row)
        return rows

    try:
        return _run(device)
    except Exception as e:
        if device == "cpu":
            raise
        print(f"[qa] {device} 听写失败（{e}），降级 CPU 重试", flush=True)
        _MODELS.pop((model_name, device, settings["compute_type"]), None)
        return _run("cpu")


def word_spans(seg, duration=math.inf):
    """Use complete, ordered, text-equivalent word alignments only."""
    rows, previous = [], max(0, float(seg["start"]) - 0.05)
    if not isinstance(seg.get("words"), list):
        return []
    for w in seg["words"]:
        if not isinstance(w, dict):
            return []
        if not isinstance(w.get("word"), str):
            return []
        text = normalize(w["word"])
        if not text:
            continue
        a, b = w.get("start"), w.get("end")
        if (type(a) not in (int, float) or type(b) not in (int, float)
                or not previous <= a < b <= min(duration, float(seg["end"]) + 0.05)):
            return []
        rows.append((text, a, b))
        previous = b
    return rows if "".join(x[0] for x in rows) == normalize(seg["text"]) else []


def _timed_chars(segments: list[dict]) -> list[dict]:
    """把 ASR 片段展开成归一化字符序列，并按字数线性插值时间。

    Whisper 常把同一句话切成多个 2 秒块，也会把几句短句合并成一块；
    字符级时间轴让后续对齐不再依赖 ASR 的片段边界。
    """
    chars: list[dict] = []
    for seg_idx, seg in enumerate(segments):
        text = normalize(seg.get("text", ""))
        if not text:
            continue
        spans = word_spans(seg) if not seg.get("timing_fallback") else []
        for group, start, end in spans or [(text, float(seg["start"]), float(seg["end"]))]:
            step = max(0.0, end - start) / len(group)
            for i, ch in enumerate(group):
                chars.append({"char": ch, "segment": seg_idx,
                              "start": round(start + step * i, 3),
                              "end": round(start + step * (i + 1), 3)})
    return chars


def _char_range_time(chars: list[dict], start_idx: int, end_idx: int) -> tuple[float, float] | None:
    if end_idx <= start_idx or not chars:
        return None
    return chars[start_idx]["start"], chars[end_idx - 1]["end"]


def match_lines(lines: list[str], segments: list[dict]) -> dict:
    """把全部台词与全部 ASR 字符做一次单调对齐，并找出实质性的插入人声。

    旧实现按“一句台词对一个 ASR 片段”匹配，遇到同音误识别、一句被切成多段、
    句首短语气词时，会把替换字和未覆盖字累计成“多出人声”。这里改为：

    * 台词和 ASR 都拼成字符序列，用 SequenceMatcher 做全局字符对齐；
    * 每句台词按命中字符覆盖率判断是否对上，并映射回 ASR 时间；
    * 同长度的 replace 多为同音字误识别，不算新增人声；
    * 只有 insert，或 replace 中明显多出的 ASR 字符数达到 EXTRA_CHARS，才判 extra；
    * 不足阈值的短语气词/识别噪声放 minor_insertions，只提示不判失败。
    """
    from fact_review import NUMBER, number

    norm_lines = [normalize(line) for line in lines]
    chars = _timed_chars(segments)
    heard = "".join(item["char"] for item in chars)
    # Map equivalent numeral spellings to the same token without losing the
    # first/last word boundary, even when Whisper used one word per digit.
    canonical = [NUMBER.sub(number, s) for s in norm_lines]
    if heard != "".join(norm_lines) and "".join(canonical) == NUMBER.sub(number, heard):
        norm_lines = canonical
        for m in reversed(list(NUMBER.finditer(heard))):
            first, last = chars[m.start()], chars[m.end()-1]
            chars[m.start():m.end()] = [{**first, "char": c, "end": last["end"]} for c in number(m)]
    line_spans: list[tuple[int, int]] = []
    expected_parts: list[str] = []
    cursor = 0
    for text in norm_lines:
        line_spans.append((cursor, cursor + len(text)))
        expected_parts.append(text)
        cursor += len(text)
    expected_text = "".join(expected_parts)

    asr_text = "".join(item["char"] for item in chars)
    matches: list[dict] = [{"line": line, "matched": False} for line in lines]

    if expected_text and asr_text:
        matcher = difflib.SequenceMatcher(None, expected_text, asr_text, autojunk=False)
        blocks = matcher.get_matching_blocks()

        for line_idx, (line_start, line_end) in enumerate(line_spans):
            line_len = max(1, line_end - line_start)
            hit_chars = 0
            asr_start_idx: int | None = None
            asr_end_idx: int | None = None

            for exp_i, asr_j, size in blocks:
                if size <= 0:
                    continue
                overlap_start = max(line_start, exp_i)
                overlap_end = min(line_end, exp_i + size)
                if overlap_end <= overlap_start:
                    continue

                overlap = overlap_end - overlap_start
                hit_chars += overlap
                mapped_start = asr_j + (overlap_start - exp_i)
                mapped_end = mapped_start + overlap
                if asr_start_idx is None or mapped_start < asr_start_idx:
                    asr_start_idx = mapped_start
                if asr_end_idx is None or mapped_end > asr_end_idx:
                    asr_end_idx = mapped_end

            coverage = hit_chars / line_len
            matches[line_idx]["similarity"] = round(coverage, 3)
            if coverage >= MATCH_THRESHOLD and asr_start_idx is not None and asr_end_idx is not None:
                time_range = _char_range_time(chars, asr_start_idx, asr_end_idx)
                matches[line_idx].update({
                    "matched": True,
                    "segment": chars[asr_start_idx]["segment"],
                    "start": time_range[0],
                    "end": time_range[1],
                })

    extra: list[dict] = []
    minor_insertions: list[dict] = []
    if expected_text and asr_text:
        for tag, exp_i1, exp_i2, asr_j1, asr_j2 in matcher.get_opcodes():
            inserted = 0
            if tag == "insert":
                inserted = asr_j2 - asr_j1
            elif tag == "replace":
                # 等长替换通常是同音字/近音字识别错误；只统计 ASR 侧净增长，
                # 避免把“舒意→疏易”这类替换误报成额外台词。
                inserted = max(0, (asr_j2 - asr_j1) - (exp_i2 - exp_i1))
            if inserted <= 0:
                continue

            time_range = _char_range_time(chars, asr_j1, asr_j2)
            if time_range is None:
                continue
            item = {
                "start": time_range[0],
                "end": time_range[1],
                "text": asr_text[asr_j1:asr_j2],
                "chars": inserted,
                "alignment": tag,
            }
            if inserted >= EXTRA_CHARS:
                extra.append(item)
            else:
                minor_insertions.append(item)

    return {
        "matches": matches,
        "extra": extra,
        "minor_insertions": minor_insertions,
    }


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


QA_VERSION = 2


def matches_shot(result: dict, shot: dict) -> bool:
    """仅核对听写判定与当前台词。使用片段前还须核对媒体哈希。"""
    return (result.get("verdict") == "pass" and result.get("qa_version") == QA_VERSION
            and result.get("expected") == (shot.get("lines") or [])
            and bool(result.get("no_dialogue")) == bool(shot.get("no_dialogue")))


def accepted(result: dict, shot: dict, clip: Path) -> bool:
    return (matches_shot(result, shot) and clip.is_file()
            and result.get("clip_sha") == file_sha256(clip))


def apply_match_result(result: dict, lines: list[str], segments: list[dict]) -> dict:
    """把台词匹配结果写入 ASR 记录，并统一生成 verdict/reasons/warnings。"""
    reasons: list[str] = []
    for k in ("matches", "extra", "minor_insertions", "warnings", "note", "fact_issues"):
        result.pop(k, None)
    result["qa_version"] = QA_VERSION
    if not lines and result.get("no_dialogue"):
        result["expected"] = []
        if any(normalize(s.get("text", "")) for s in segments):
            reasons.append("无对白镜检测到人声")
        result["verdict"] = "fail" if reasons else "pass"
    elif lines:
        m = match_lines(lines, segments)
        result["expected"] = lines
        result["matches"] = m["matches"]
        result["extra"] = m["extra"]
        result["minor_insertions"] = m.get("minor_insertions", [])
        result["warnings"] = [
            f"短插入/语气词（未达 {EXTRA_CHARS} 字阈值，仅提示）："
            f"{x['start']:.2f}–{x['end']:.2f}s「{x['text']}」"
            for x in result["minor_insertions"]
        ]
        reasons += [f"缺句或含混：「{x['line']}」没有对上听写结果" for x in m["matches"] if not x["matched"]]
        reasons += [f"多出人声：{x['start']:.2f}–{x['end']:.2f}s「{x['text']}」" for x in m["extra"]]
        # pass / fail；无 lines 时为 unchecked——「没检查」不等于「已通过」，续跑不认 unchecked
        result["verdict"] = "pass" if not reasons else "fail"
    else:
        result["expected"] = []
        result["note"] = "shots.json 没有给该镜头写 lines，未做台词比对，请人工听一遍"
        result["verdict"] = "unchecked"
    result["reasons"] = reasons
    spans = [x for x in result.get("matches", []) if x.get("matched")]
    result["first_speech_sec"] = spans[0]["start"] if spans else None
    result["max_line_gap_sec"] = max((round(max(0, b["start"] - a["end"]), 3)
                                      for a, b in zip(spans, spans[1:])), default=None)
    from fact_review import issues
    result["fact_issues"] = issues(lines, segments)
    if result["fact_issues"]:
        result.setdefault("warnings", []).append("宣传事实有差异，需复听后再交付")
    return result


def run(clip: Path, lines: list[str], out_dir: Path, model_name: str = DEFAULT_MODEL,
        make_sheet: bool = True, device: str | None = None, vad: bool = True, no_dialogue: bool = False, *, settings=None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    settings = settings or profile(model_name, device or default_asr_device(), vad)
    actual = {}
    started = time.monotonic()
    segments = transcribe(clip, model_name, settings["device"], vad, settings=settings, actual=actual)
    result: dict = {
        "clip": str(clip), "clip_sha": file_sha256(clip), "model": model_name,
        "asr_sec": round(time.monotonic() - started, 3),
        "segments": segments, "no_dialogue": no_dialogue, "asr_profile": settings, "runtime": actual,
    }
    ffmpeg = require_ffmpeg()
    duration = probe_duration(ffmpeg, clip)
    result["duration"] = round(duration, 3)
    previous = 0
    for seg in segments:
        spans = word_spans(seg, duration)
        if not spans or spans[0][1] < previous:
            seg["timing_fallback"] = True
        previous = max(previous, spans[-1][2] if spans else seg["end"])
    apply_match_result(result, lines, segments)
    result["timing_fallbacks"] = sum(bool(s.get("timing_fallback")) for s in segments)
    if make_sheet:
        png = out_dir / f"{clip.stem}_sheet.png"
        sheet(ffmpeg, clip, duration, png)
        if result["verdict"] == "pass":
            # 通过版额外导出压缩 jpg 进 git（.gitignore 只放行 *_sheet.jpg），Mac 端可直接看图
            export_sheet_jpg(ffmpeg, png)
    out = out_dir / f"{clip.stem}.asr.json"
    save_result(out, result)
    return result


def replay(cached_path: Path, lines: list[str], out_dir: Path) -> tuple[dict, Path]:
    """用新匹配算法重判旧 ASR 缓存，不重新加载 Whisper，也不重新生成视频。"""
    cached_path = cached_path.resolve()
    cached = json.loads(cached_path.read_text(encoding="utf-8-sig"))
    segments = cached.get("segments") or []
    result = dict(cached)
    apply_match_result(result, lines, segments)

    clip_name = cached.get("clip")
    if clip_name:
        # 缓存里是 Windows 绝对路径；PureWindowsPath 同时认 \ 和 /，Mac 上重判也能取对文件名
        stem = Path(PureWindowsPath(str(clip_name)).name).stem
    else:
        stem = cached_path.name
        if stem.endswith(".asr.json"):
            stem = stem[:-len(".asr.json")]
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{stem}.asr.json"
    save_result(out_path, result)

    # 缓存重判把 fail 改成 pass 时，原 PNG 过程稿还在；补导出压缩 JPG，
    # 让该镜头满足“通过版 sheet.jpg 进 git 供 Review”的交付约定。
    if result.get("verdict") == "pass":
        png_path = out_dir / f"{stem}_sheet.png"
        if png_path.is_file():
            try:
                export_sheet_jpg(require_ffmpeg(), png_path)
            except Exception as e:
                print(f"[qa] 提示：ASR 结论已保存，但压缩抽帧图未更新：{e}", file=sys.stderr)

    return result, out_path


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="逐段 ASR 听写质检")
    ap.add_argument("clip", nargs="?", help="要质检的片段 mp4；使用 --replay-asr 时可省略")
    ap.add_argument("--replay-asr", default=None, help="从已有 .asr.json 的 segments 重新比对，不重新听写")
    ap.add_argument("--shots", required=True, help="shots.json 路径（台词来源）")
    ap.add_argument("--shot", required=True, help="镜头 id，如 shot_01")
    ap.add_argument("--out", default=None, help="产物目录，默认 <项目>/03_分镜/qa")
    ap.add_argument("--asr-model", default=DEFAULT_MODEL, help="faster-whisper 模型，默认 small")
    ap.add_argument("--asr-device", default=None, choices=["auto", "cuda", "cpu"],
                    help="听写设备；默认 cpu，可用 AIVIDEO_ASR_DEVICE 覆盖")
    ap.add_argument("--no-vad", action="store_true", help="关闭 VAD 静默过滤（对照误杀时用）")
    ap.add_argument("--no-sheet", action="store_true", help="不生成抽帧拼图")
    a = ap.parse_args()

    shots_path = Path(a.shots).resolve()
    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    shot = next((s for s in data["shots"] if s["id"] == a.shot), None)
    if shot is None:
        raise SystemExit(f"[qa] shots.json 中找不到镜头 {a.shot}")
    lines = [str(x) for x in shot.get("lines") or []]
    out_dir = Path(a.out).resolve() if a.out else shots_path.parent.parent / "03_分镜" / "qa"

    if a.replay_asr:
        cached_path = Path(a.replay_asr).resolve()
        if not cached_path.is_file():
            raise SystemExit(f"[qa] ASR 缓存不存在: {cached_path}")
        print(f"[qa] 使用缓存重判 {cached_path.name}，不重新听写", flush=True)
        result, out = replay(cached_path, lines, out_dir)
    else:
        if not a.clip:
            raise SystemExit("[qa] 请提供片段 mp4，或使用 --replay-asr 指定已有 ASR JSON")
        clip = Path(a.clip).resolve()
        if not clip.is_file():
            raise SystemExit(f"[qa] 片段不存在: {clip}")
        print(f"[qa] 听写 {clip.name}（模型 {a.asr_model}，首次使用会下载模型）", flush=True)
        result = run(clip, lines, out_dir, a.asr_model,
                     not a.no_sheet, a.asr_device or default_asr_device(), not a.no_vad)
        out = out_dir / f"{clip.stem}.asr.json"

    for s in result["segments"]:
        print(f"[qa]   {s['start']:.2f}–{s['end']:.2f}  {s['text']}")
    for warning in result.get("warnings", []):
        print(f"[qa] 提示：{warning}")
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
