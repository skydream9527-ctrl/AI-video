#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 shots.json + 变速后素材的实际时长 + 听写结果，自动算出剪辑计划和验收要求。

叠化点、字幕时间、BGM 区间、尾卡区间以前都是手算后写进剪辑需求，改一次变速倍率就要
整表重算；本脚本从实测数据出发一次算完，是这些数字的唯一来源。

用法：
  python pipeline/edit_plan.py <项目>/05_ComfyUI工作流/shots.json [--tail 2.0] [--target-total 45]
前置条件：已跑过 bridge.py run-project（或 local_speedup.py + qa_shot.py），
  <项目>/04_切片视频/fast/fast_01..NN.mp4 与 <项目>/03_分镜/qa/fast_01..NN.asr.json 齐备。
产物（写入 <项目>/06_剪映工程/，与项目目录骨架一致）：
  edit_plan.json、timeline.json、subtitles.srt、剪辑说明.md。剪映精修另用 aiv.py jy <项目> prepare。
BGM 查找顺序：本项目 02_素材/BGM_*.mp3 → 系列共享 视频项目/_系列共享/BGM_*.mp3。
shots.json 可选顶层 tail_subtitle：尾卡静帧上的文字轨字幕（承接「金句移到尾卡」创作规则）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import asset_paths
import rules
from export_spec import expectation
from shot_spec import fast_stem
import post
import visual_review
from ffmpeg_path import probe_duration, require_ffmpeg
from jy_rounds import SUB_LINE_LIMIT as LINE_LIMIT
from jy_rounds import build_rounds, check_limits, preset, subtitle_style, transition_note
from overrides import validate_subtitle_timing
from qa_shot import accepted, match_lines
from state import file_sha256, load
from store_locator import store_subdir

TAIL_DISSOLVE = 0.3  # 尾卡入场叠化时长（秒）
SUB_PAD = 0.2        # 字幕比语音提前/延后的余量（秒）
PUNCT = "，。！？；：、,.!?;:"
KEEP_TOGETHER = re.compile(r"左下角|右下角|下班|团购|动作|直接|一半|今晚|七十分钟|云舒意境|[0-9]+(?:分钟|小时|元)?")


def wrap_line(text: str, limit: int = LINE_LIMIT) -> list[str]:
    """按标点断行，每行不超过 limit 个字；超过上限的长句尽量均分成几行。"""
    pieces = []
    for chunk in re.findall(rf"[^{PUNCT}]+[{PUNCT}]?", str(text).strip()):
        while len(chunk) > limit:
            parts = -(-len(chunk) // limit)
            size = len(chunk) // parts
            # 在行数和字数上限内挪动切点，避免把“左下角”等词切开。
            for match in KEEP_TOGETHER.finditer(chunk):
                if match.start() < size < match.end():
                    choices = [k for k in match.span() if 0 < k <= limit
                               and 0 < len(chunk) - k <= (parts - 1) * limit
                               and chunk[k] not in PUNCT]
                    if choices:
                        size = min(choices, key=lambda k: abs(k - size))
                    break
            pieces.append(chunk[:size])
            chunk = chunk[size:]
        pieces.append(chunk)
    lines, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) > limit:
            lines.append(cur)
            cur = ""
        cur += piece
    if cur:
        lines.append(cur)
    return lines


def _find(directory: Path, pattern: str) -> Path | None:
    return next(iter(sorted(directory.glob(pattern))), None) if directory.is_dir() else None


def _shared_asset_dirs(project: Path) -> list[Path]:
    """按优先级返回可查找共享素材（BGM/门头尾卡/片头静帧）的目录列表。"""
    dirs = [project / "02_素材", project / "02_素材" / "raw"]
    # 兼容新门店级目录结构：stores/<店名>/campaigns/<战役>/episodes/<ep> -> stores/<店名>/shared_assets
    for parent in project.parents:
        shared = parent / "shared_assets"
        if shared.is_dir():
            dirs.append(shared)
            break
    store_shared = store_subdir(project, "shared_assets")  # 单条项目经 project.json 的 store_ref 复用门店
    if store_shared and store_shared.resolve() not in {d.resolve() for d in dirs}:
        dirs.append(store_shared)
    legacy_shared = project.parent / "_系列共享"
    if legacy_shared.is_dir():
        dirs.append(legacy_shared)
    return dirs


def _find_in_assets(project: Path, pattern_or_name: str) -> Path | None:
    cand = Path(pattern_or_name)
    if cand.is_file():
        return cand.resolve()
    for d in _shared_asset_dirs(project):
        direct = d / pattern_or_name
        if direct.is_file():
            return direct.resolve()
        matched = _find(d, pattern_or_name)
        if matched:
            return matched.resolve()
    return None


def _find_bgm(project: Path, data=None) -> Path | None:
    data = data or {}
    name = post.options(data).get("bgm")
    if name:
        for folder in _shared_asset_dirs(project):
            candidate = folder / name
            if candidate.is_file() and candidate.resolve().is_relative_to(folder.resolve()):
                return candidate.resolve()
        raise ValueError(f"指定的背景音乐不存在 {name}")
    if data.get("edit_style"):
        preferred = _find_in_assets(project, f"BGM_{preset(data['edit_style'])['name']}_*.mp3")
        if preferred:
            return preferred
    return _find_in_assets(project, "BGM_*.mp3")


def _reviewed_timing(shot: dict) -> dict | None:
    if "subtitle_timing" not in shot:
        return None
    timing = shot["subtitle_timing"]
    try:
        validate_subtitle_timing(timing, len(shot.get("lines") or []))
    except ValueError as exc:
        raise SystemExit(f"[edit_plan] {shot['id']} {exc}") from exc
    return timing


def build_plan(data: dict, durations: dict, asr: dict, tail_file: str | None,
               tail_duration: float | None = None, opening_card: dict | None = None) -> dict:
    """data 为 shots.json；durations 为 {镜头 id: 变速后时长}；asr 为 {镜头 id: 听写片段列表}。"""
    style = post.style(data)
    if tail_duration is None:
        tail_duration = style["tail"]
    factor = data["speedup"]["factor"]
    opening_cfg = opening_card if opening_card is not None else data.get("opening_card")
    opening = None
    t = 0.0
    if isinstance(opening_cfg, dict) and opening_cfg.get("file"):
        op_dur = float(opening_cfg.get("duration", 0.8))
        op_mode = str(opening_cfg.get("mode") or "overlay").strip().lower()
        if op_mode not in ("overlay", "prepend"):
            op_mode = "overlay"
        opening = {
            "file": Path(str(opening_cfg["file"])).name,
            "start": 0.0,
            "end": round(op_dur, 3),
            "duration": round(op_dur, 3),
            "mode": op_mode,
        }
        if op_mode == "prepend":
            t = op_dur

    segments, transitions, subtitles = [], [], []
    shots = data["shots"]
    for i, shot in enumerate(shots, 1):
        d = durations[shot["id"]]
        segments.append({"id": shot["id"], "file": fast_stem(shot, i) + ".mp4", "start": round(t, 3),
                        **({k: shot[k] for k in ("beat_id", "change", "story_kind", "cut_in")}
                           if "story_kind" in shot else {}),
                        **({"broll": True} if shot.get("broll") else {}),
                        "end": round(t + d, 3), "duration": d})
        lines = [str(x) for x in shot.get("lines") or []]
        timing = _reviewed_timing(shot)
        if lines:
            m = match_lines(lines, asr[shot["id"]])
            missing = [x["line"] for x in m["matches"] if not x["matched"]]
            if missing:
                raise SystemExit(f"[edit_plan] {shot['id']} 的台词没有对上听写结果：{missing}")
            # 听写合并两句时字数插值可能跨过静默。复听后的区间已包含显示余量。
            if timing and timing["spans"][-1][1] > d:
                raise SystemExit(f"[edit_plan] {shot['id']} 字幕校时超过片长")
            for n, x in enumerate(m["matches"]):
                if timing:
                    a, b = timing["spans"][n]
                    start, end = t + a, t + b
                else:
                    start = t + max(x["start"] - SUB_PAD, 0)
                    end = t + min(x["end"] + SUB_PAD, d)
                subtitles.append({"shot": shot["id"], "start": round(start, 3), "end": round(end, 3),
                                  "lines": wrap_line(x["line"])})
        t += d
        if i < len(shots) and shots[i].get("cut_in") != "hard":
            transitions.append({"time": round(t, 3), "duration": style["transition"]})

    # 只调整自动对齐的字幕。复听校时已含显示余量，跨镜头也要保留其起止时间。
    reviewed = {shot["id"] for shot in shots if shot.get("subtitle_timing")}
    resolved = rules.resolve_subtitle_overlaps(subtitles, reviewed_shots=reviewed)
    errors, _ = rules.run("timeline", {"subtitles": resolved})
    if errors:
        raise SystemExit("[edit_plan] " + "；".join(errors))
    adjustments = [
        {"shot": new["shot"], "lines": new["lines"], "from": [old["start"], old["end"]],
         "to": [new["start"], new["end"]]}
        for old, new in zip(sorted(subtitles, key=lambda s: s["start"]), resolved)
        if (old["start"], old["end"]) != (new["start"], new["end"])
    ]
    subtitles = resolved

    body_end = round(t, 3)
    total = body_end
    tail = None
    if tail_file:
        tail = {"file": tail_file, "start": body_end, "end": round(body_end + tail_duration, 3),
                "dissolve": TAIL_DISSOLVE}
        # 创作规则出口：段内容不下时金句/补充卖点移到尾卡字幕（剪映文字轨，不新增台词）
        tail_text = str(data.get("tail_subtitle") or "").strip()
        if tail_text:
            tail["subtitle"] = wrap_line(tail_text)
        total = tail["end"]
    return {
        "project": data.get("project", ""),
        "speedup_factor": factor,
        "style": style,
        "voice_gain": style.get("voice_gain_db", 0),
        "opening_card": opening,
        "segments": segments,
        "transitions": transitions,
        "subtitles": subtitles,
        "subtitle_adjustments": adjustments,
        "bgm": {"start": 0, "end": total, "volume_db": style["gain"], "fade_out": 0.4},
        "tail_card": tail,
        "total": total,
    }


def render_markdown(plan: dict, name: str, export_name: str, bgm_file: str | None) -> str:
    segs, tail, total = plan["segments"], plan["tail_card"], plan["total"]
    opening_card = plan.get("opening_card")
    n = len(segs)
    seg_text = "，".join(f"`{s['file']}` 放 {s['start']:.2f}–{s['end']:.2f}s" for s in segs)
    if opening_card:
        if opening_card["mode"] == "prepend":
            opening_card_block = (
                f"**片头真实门头静帧（独立前置）**：附件 `{opening_card['file']}` 放在主轨 "
                f"**{opening_card['start']:.2f}–{opening_card['end']:.2f}s**（时长 {opening_card['duration']:.2f}s），"
                "等比例铺满 720×1280、不裁切招牌文字、不加动画/特效/缩放。\n\n"
            )
        else:
            opening_card_block = (
                f"**片头真实门头静帧（画中画叠加，不拉长总时长）**：附件 `{opening_card['file']}` 作为实拍静帧叠加在 "
                f"`{segs[0]['file']}` 开头 **{opening_card['start']:.2f}–{opening_card['end']:.2f}s**"
                f"（时长 {opening_card['duration']:.2f}s），等比例铺满 720×1280、不裁切招牌文字、不加动画/特效/缩放，"
                "不改变底层主视频与原声位置。\n\n"
            )
    else:
        opening_card_block = ""

    if tail:
        opening = f"按顺序拼接 {n} 段素材，再接门店招牌静帧尾卡，成片总长约 **{total:.2f} 秒**。"
        tail_block = (
            f"**门头尾卡**：附件 `{tail['file']}`（由门店实拍门头裁成 720×1280 竖版，招牌文字清晰完整，"
            f"上下为同图虚化背景）。\n作为**静帧图片**放在画面主轨 **{tail['start']:.2f}–{tail['end']:.2f}s**"
            f"（时长 {tail['end'] - tail['start']:.1f}s），等比例铺满、不留黑边、不裁切招牌文字、不加任何动画/特效/滤镜/缩放运动。\n"
            f"**衔接**：{tail['start']:.2f}s 处用 **{tail['dissolve']:.1f} 秒「叠化」（交叉溶解）** 从最后一个视频画面过渡到尾卡，"
            "不经过黑场、不加闪黑/马赛克/碎片等其它转场。\n"
            "**尾卡结尾和最后一镜都不要加任何不透明度淡出出场动画**（剪映的淡出动画会导出球形收缩、水平细带和末尾回亮）；"
            "最后一帧停在门头静帧上即可。\n\n"
        )
        if tail.get("subtitle"):
            tail_block += (
                f"**尾卡字幕（剪映文字轨，随本轮导出）**：在尾卡区间 {tail['start']:.2f}–{tail['end']:.2f}s "
                f"添加一条字幕，文本逐字为「{'／'.join(tail['subtitle'])}」（`／` 表示换行）；"
                f"白色普通字体、水平居中，放在画面高度约 {plan['style'].get('tail_center', .80):.0%} 处（招牌下方），不遮挡招牌文字；"
                "不加动画/花字/描边动效。这是台词之外的补充文案，不配语音。\n\n"
            )
        last_rule = f"最后一条 {plan['subtitles'][-1]['end']:.1f}s 结束，**不跨进门头尾卡区间**。" if plan["subtitles"] else ""
    else:
        opening = f"按顺序拼接 {n} 段素材，成片总长约 **{total:.2f} 秒**。"
        tail_block = ""
        last_rule = ""
    subs = plan["subtitles"]
    if subs:
        table = "\n".join(f"| {s['start']:.1f}–{s['end']:.1f} | {'／'.join(s['lines'])} |" for s in subs)
        sub_block = (
            f"**字幕（{len(subs)} 条，必须加在剪映文字轨）**：按台词原文逐字添加。\n"
            f"{subtitle_style(plan)}\n\n"
            f"**字幕时间已按各段实测语音对齐**，`／` 表示换行：\n\n| 起止时间 | 字幕文本 |\n|---|---|\n{table}\n\n"
            f"每行文字必须逐字与台词一致，不得改写、删字或合并成一行；{last_rule}\n\n"
        )
    else:
        sub_block = ""
    if bgm_file:
        bgm_source = f"**沿用本系列同一首曲子**（附件 `{bgm_file}`，可直接导入），不上第二条"
    else:
        bgm_source = "选 1 条" + plan["style"]["music"]
    factor = plan["speedup_factor"]
    if abs(factor - 1.0) <= 1e-6:
        speed_note = "本版保持 1.0 倍原速（未提速、仅统一 720×1280 规格），**不是配音**。"
    else:
        speed_note = f"本版只对整段做了 {factor} 倍整体变速（画面与原声同步提速、音高不变），**不是配音**。"
    summary_items = [
        f"画布 `720×1280 / 24fps`",
        f"总长 `{total:.2f}s`",
        f"主片 `{n}` 段",
        f"正片字幕 `{len(subs)}` 条",
    ]
    if opening_card:
        summary_items.append(f"片头静帧 `{opening_card['file']} ({opening_card['duration']:.2f}s/{opening_card['mode']})`")
    if tail:
        summary_items.append(f"尾卡 `{tail['file']} ({tail['end'] - tail['start']:.1f}s)`")
    summary_items.append(f"BGM `{bgm_file or '沿用同系列'} (0–{total:.2f}s, {plan['bgm']['volume_db']}dB)`")
    summary_line = "**本轮规格速览**：" + " ｜ ".join(summary_items) + "。\n\n"
    return (
        f"新建**竖版 9:16（720×1280）**工程「{name}」，{opening}\n\n"
        f"{summary_line}"
        f"{opening_card_block}"
        f"**素材与缩放**：{seg_text}。\n"
        "各段素材已是 720×1280 / 24fps，**等比例铺满画面、不加模糊背景、不裁切、不非等比拉伸**；"
        "以素材实际时长首尾相接为准，误差不超过 0.05s。画面轨道除转场、片头静帧、尾卡外不改动。\n\n"
        f"**节奏**：{plan['style']['rhythm']}。**转场**：{transition_note(plan)}"
        "禁止闪黑、马赛克、碎片/网格溶解、百叶窗、缩放、旋转以及任何其它转场。"
        "衔接处音频做 0.15s 交叉淡化，**不得切掉任何一句台词的尾字**；若交叉淡化会切字，只对画面叠化、音频不做淡化。\n\n"
        f"**原声（最高优先级）**：实拍动效段保持静音，其他镜头自带的中文对白是视频模型（MiniMax H3）原生生成、口型与语音已对齐，"
        f"{speed_note}"
        "**保留全部原声与环境音，禁止配音、TTS、朗读、变声、替换人声、静音主视频原声、自动音量、ducking、人声增强**，"
        "不得在时间线上改动对白位置。\n\n"
        f"{sub_block}"
        f"**BGM（必须随本轮导出）**：只选 **1 条**舒缓治愈轻音乐（钢琴 / 木吉他 / 轻氛围，BPM 60–75），"
        f"为与同系列前几条保持一致，{bgm_source}；"
        f"**这条连续覆盖 0–{total:.2f}s**，不分段、不重起播、不换曲、不加第二段音乐；"
        f"**音量约 {plan['bgm']['volume_db']}dB，比常规再小一点**，明显低于人声，只为保持全片氛围一致；"
        "不加 ducking / 自动音量，只在最后 0.4s 做自然音量淡出。**总线峰值 ≤ -1.5dB**。禁止本地叠 BGM。\n\n"
        f"{tail_block}"
        "其它：不添加贴纸、滤镜、片头片尾模板、logo、水印或本说明之外的任何元素"
        + (f"；不新增第 {len(subs) + 1} 条字幕。\n\n" if subs else "。\n\n")
        + f"**导出**：720×1280、MP4、24fps、H.264 + AAC，文件名 `{export_name}`，保存到项目的 `07_交付/` 目录。\n\n"
        "完成后请列出：各段与片头/尾卡起止时间、转场类型与时长、字幕条数与实际字号/位置、BGM 条数与区间及音量、导出文件路径。\n"
    )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="shots.json + 实测时长 + 听写 -> 剪辑计划与验收要求")
    ap.add_argument("shots", help="shots.json 路径")
    ap.add_argument("--tail", type=float, default=None, help="门头尾卡时长（秒），0 表示不加尾卡")
    ap.add_argument("--target-total", type=float, default=None,
                    help="目标成片总长（秒）；给出后按实测正片反算尾卡时长，覆盖 --tail")
    ap.add_argument("--opening", default=None, help="片头真实门头静帧文件名或路径（覆盖 shots.json 的 opening_card）")
    ap.add_argument("--opening-duration", type=float, default=0.8, help="片头静帧时长（秒）")
    ap.add_argument("--opening-mode", choices=["overlay", "prepend"], default="overlay",
                    help="overlay 叠在第一段开头不加长成片；prepend 独立前置")
    a = ap.parse_args()

    shots_path = Path(a.shots).resolve()
    if not shots_path.is_file():
        raise SystemExit(f"[edit_plan] shots.json 不存在: {shots_path}")
    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    project = shots_path.parent.parent
    fast_dir = project / "04_切片视频" / "fast"
    qa_dir = project / "03_分镜" / "qa"
    out_dir = project / "06_剪映工程"

    ffmpeg = None  # 懒加载：asr.json 已带实测时长时全程不需要 ffmpeg
    book = load(project / "state.json", project.name)
    try:
        visual_review.require(project, data, book)
    except ValueError as exc:
        raise SystemExit(f"[edit_plan] {exc}") from exc
    import fact_review
    fact_review.require(project, data)
    durations, asr = {}, {}
    for i, shot in enumerate(data["shots"], 1):
        if shot.get("broll"):
            durations[shot["id"]] = shot["seconds"]
            continue
        fast = fast_dir / (fast_stem(shot, i) + ".mp4")
        if not fast.is_file():
            raise SystemExit(f"[edit_plan] 缺少变速素材 {fast}，先运行 bridge.py run-project")
        speed = book["shots"].get(shot["id"], {}).get("speed", {})
        if (speed.get("subtitle_mask") != shot.get("subtitle_mask")
                or (shot.get("subtitle_mask") and speed.get("dst_sha") != file_sha256(fast))):
            raise SystemExit(f"[edit_plan] {shot['id']} 字幕修补与变速素材不一致，请先续跑 video")
        asr_file = qa_dir / (fast.stem + ".asr.json")
        if not asr_file.is_file():
            raise SystemExit(f"[edit_plan] 缺少变速后听写结果 {asr_file}，先运行 bridge.py run-project 或 qa_shot.py")
        qa = json.loads(asr_file.read_text(encoding="utf-8-sig"))
        if not accepted(qa, shot, fast):
            raise SystemExit(f"[edit_plan] {fast.name} 听写未通过或已过期，重新质检后再剪辑")
        timing = _reviewed_timing(shot)
        if timing and timing["fast_sha"] != qa["clip_sha"]:
            raise SystemExit(f"[edit_plan] {fast.name} 已更换，请重新核对 subtitle_timing")
        asr[shot["id"]] = qa["segments"]
        # 复用 qa_shot 已实测的时长（听写确实是这条素材的才可信），避免重复全量解码
        d = qa.get("duration")
        if isinstance(d, (int, float)) and d > 0 and _asr_matches(qa, asr_file, fast):
            durations[shot["id"]] = float(d)
        else:
            ffmpeg = ffmpeg or require_ffmpeg()
            durations[shot["id"]] = probe_duration(ffmpeg, fast)

    tail_duration = a.tail if a.tail is not None else preset(data.get("edit_style"))["tail"]
    if a.target_total is not None:
        body = sum(durations[s["id"]] for s in data["shots"])
        opening_dur = 0.0
        raw_op = None
        if a.opening:
            raw_op = {"duration": a.opening_duration, "mode": a.opening_mode}
        elif isinstance(data.get("opening_card"), dict):
            raw_op = data["opening_card"]
        if isinstance(raw_op, dict) and str(raw_op.get("mode") or "overlay").strip().lower() == "prepend":
            opening_dur = float(raw_op.get("duration", 0.8))
        tail_duration = round(a.target_total - opening_dur - body, 3)
        if tail_duration < 0.5:
            raise SystemExit(
                f"[edit_plan] 目标 {a.target_total:.2f}s 太短：片头 {opening_dur:.2f}s + 正片 {body:.2f}s "
                f"之后尾卡只剩 {tail_duration:.3f}s"
            )
        print(f"[edit_plan] 目标 {a.target_total:.2f}s → 尾卡 {tail_duration:.3f}s"
              f"（片头 {opening_dur:.2f}s + 正片 {body:.2f}s）", flush=True)
    tail = _find_in_assets(project, "门头尾卡*.jpg") if tail_duration > 0 else None
    opening_path = None
    opening_cfg = None
    if a.opening:
        opening_path = _find_in_assets(project, a.opening)
        opening_cfg = {
            "file": opening_path.name if opening_path else Path(a.opening).name,
            "duration": a.opening_duration,
            "mode": a.opening_mode,
        }
    elif isinstance(data.get("opening_card"), dict) and data["opening_card"].get("file"):
        raw_op = data["opening_card"]
        opening_path = _find_in_assets(project, str(raw_op["file"]))
        opening_cfg = dict(raw_op)
        if opening_path:
            opening_cfg["file"] = opening_path.name

    bgm = _find_bgm(project, data)
    if bgm is None:
        print("[edit_plan] 提示: 本项目与共享素材目录都没有 BGM_*.mp3，ffmpeg 成片将没有配乐，"
              "建议把系列同款曲放到门店 shared_assets/BGM_*.mp3 后重跑", flush=True)
    if opening_cfg and opening_path is None:
        raise SystemExit(f"[edit_plan] 片头静帧文件找不到: {opening_cfg['file']}（02_素材 / 门店 shared_assets）")
    plan = build_plan(data, durations, asr, tail.name if tail else None, tail_duration, opening_card=opening_cfg)
    import timeline
    plan["bgm"]["file"] = bgm.name if bgm else None
    name = re.sub(r"^\d+_", "", project.name)
    display = str(data.get("project") or name)
    segment_files = [fast_dir / s["file"] for s in plan["segments"]]

    out_dir.mkdir(parents=True, exist_ok=True)
    rounds_dir = out_dir / "rounds"
    if rounds_dir.is_dir():
        from jy_progress import pending
        session_file = rounds_dir / "session.json"
        if session_file.is_file():
            waiting = pending(json.loads(session_file.read_text(encoding="utf-8-sig")))
            if waiting and waiting["next"] == "poll":
                raise ValueError("剪映仍有待处理任务，请先核实会话")
        _archive_rounds(rounds_dir)
    overview = render_markdown(plan, display, f"final_{name}_720P.mp4", bgm.name if bgm else None)
    (out_dir / "剪辑说明.md").write_text(overview, encoding="utf-8")
    timeline.write(out_dir, plan, [*segment_files, opening_path, tail, bgm])
    problems = check_limits("", list(filter(None, [*segment_files, opening_path, tail])))
    plan_out = dict(plan, name=name, display_name=display, jianying_problems=problems,
                    expect=expectation(plan, plan["subtitles"], True, bool(bgm)))
    (out_dir / "edit_plan.json").write_text(json.dumps(plan_out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[edit_plan] 成片约 {plan['total']:.2f}s，{len(plan['subtitles'])} 条字幕 -> {out_dir}")
    if problems:
        # 正式成片由 ffmpeg 渲染，剪映限制只影响可选的分轮精修（jy_flow 提交前会再次拦截）
        print("[edit_plan] 提示：以下轮次超出剪映提交限制，不影响 ffmpeg 成片，精修前需先精简：\n  "
              + "\n  ".join(problems), flush=True)


def prepare_rounds(out_dir, plan, data):
    """An optional sidecar, never an input of a new FFmpeg render."""
    from orchestrator import save
    from jy_progress import round_ids

    ids = round_ids(out_dir, plan)
    if ids or "expect" not in plan:
        return ids
    assets = data["assets"]

    def source(item):
        return Path(assets[item["file"]]["path"]) if item and item.get("file") else None

    rounds = build_rounds(plan, plan["display_name"], [source(s) for s in plan["segments"]],
                          source(plan.get("opening_card")), source(plan.get("tail_card")), source(plan["bgm"]))
    directory = out_dir / "rounds"
    directory.mkdir(exist_ok=True)
    session = directory / "session.json"
    if session.is_file():
        from jy_progress import started
        if started(json.loads(session.read_text(encoding="utf-8-sig"))):
            raise ValueError("已有剪映会话，先核对 jy status，不能覆盖原轮次")
    problems = write_rounds(directory, rounds, plan["display_name"], plan["name"], root=out_dir.parent)
    ids = [r["id"] for r in rounds]
    files = [directory / f"{r['id']}_{r['title']}.md" for r in rounds]
    files.extend(directory / f"{rid}_request.json" for rid in ids)
    save(directory / "manifest.json", {
        "plan_sha": file_sha256(out_dir / "edit_plan.json"), "rounds": ids, "problems": problems,
        "files": {p.name: file_sha256(p) for p in files},
    })
    return ids


def _asr_matches(qa: dict, asr_file: Path, clip: Path) -> bool:
    """听写结果是否对应这条素材：有 clip_sha 比内容哈希；老听写没有哈希时退回比较修改时间（A10）。"""
    if qa.get("clip_sha"):
        return qa["clip_sha"] == file_sha256(clip)
    return asr_file.stat().st_mtime >= clip.stat().st_mtime


# 剪映工程绑定字段（jy_flow.remember 写入）；归档 rounds/ 时要带到新目录，否则下一轮报「尚未绑定剪映工程」（P29）
JY_BINDING_KEYS = ("name", "projectId", "projectName", "timelineId", "hostConversationId", "agentSessionId")


def _archive_rounds(rounds_dir: Path) -> None:
    """重跑时把旧 rounds/ 整体归档（含已提交的会话与验收记录），不覆盖。

    session.json 里的剪映工程绑定带到新 rounds/（只带绑定字段，旧轮次的提交与导出记录留在归档里，
    verify_export 不会误取旧导出）。
    """
    if rounds_dir.is_dir() and any(rounds_dir.iterdir()):
        dest = rounds_dir.with_name(f"rounds_{datetime.now():%Y%m%d_%H%M%S_%f}")
        rounds_dir.rename(dest)
        print(f"[edit_plan] 旧轮次记录已归档 -> {dest.name}（新剪映工程请从 r01 重新提交）")
        rounds_dir.mkdir(parents=True, exist_ok=True)
        _carry_jy_binding(dest / "session.json", rounds_dir / "session.json")
    rounds_dir.mkdir(parents=True, exist_ok=True)


def _carry_jy_binding(old_session: Path, new_session: Path) -> None:
    if not old_session.is_file():
        return
    try:
        old = json.loads(old_session.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        print(f"[edit_plan] 提示：旧 session.json 无法读取（{e}），剪映工程需重新绑定", flush=True)
        return
    binding = {k: old[k] for k in JY_BINDING_KEYS if old.get(k)}
    if not binding.get("projectId"):
        return
    carried = {**binding, "tasks": [], "exports": [], "carried_from": old_session.parent.name}
    new_session.write_text(json.dumps(carried, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[edit_plan] 剪映工程绑定已沿用（{binding.get('projectName') or binding['projectId']}）", flush=True)


def write_rounds(rounds_dir: Path, rounds: list[dict], display: str, name: str, *, root=None) -> list[str]:
    """逐轮写需求 md + 提交参数 json + index.md；返回超限问题列表。"""
    problems: list[str] = []
    rows = []
    for r in rounds:
        prompt_file = rounds_dir / f"{r['id']}_{r['title']}.md"
        prompt_file.write_text(r["prompt"], encoding="utf-8")
        request = {
            "round": r["id"], "title": r["title"], "mode": r["mode"], "name": display,
            "prompt_file": prompt_file.name,
            "attachments": [{"name": p.name, **(asset_paths.reference(root, p) if root else
                                                {"path": str(p.resolve())})} for p in r["attachments"]],
            "export_title": f"{name}_{r['id']}",
            "expect": r["expect"],
        }
        (rounds_dir / f"{r['id']}_request.json").write_text(
            json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
        errs = check_limits(r["prompt"], [Path(p) for p in r["attachments"]])
        problems += [f"{r['id']}: {e}" for e in errs]
        rows.append(f"| {r['id']} | {r['title']} | {r['mode']} | {len(r['prompt'])} | {len(r['attachments'])} | "
                    f"{'⚠️ ' + '；'.join(errs) if errs else '可提交'} |")
    index = (
        f"# 剪映分轮记录：{display}\n\n"
        "| 轮次 | 内容 | 方式 | 需求字符 | 附件 | 本地预检 |\n|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
        "每轮固定三步（在仓库根目录执行），验收 FAIL 不进下一轮：\n\n"
        "```\n"
        "python pipeline/jy_flow.py submit <本目录>/rNN_request.json\n"
        "python pipeline/jy_flow.py export <本目录>/rNN_request.json\n"
        "python pipeline/verify_export.py <本目录>/rNN_request.json\n"
        "```\n\n"
        "会话绑定与每次提交/导出回执记录在 session.json，验收结果写 rNN_verify.md；本目录整体进 git。\n"
    )
    (rounds_dir / "index.md").write_text(index, encoding="utf-8")
    return problems

if __name__ == "__main__":
    main()
