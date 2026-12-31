#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""脚本/分镜阶段「剪映可剪辑性预检」：不出片、不烧卡，先算清剪映侧接不接得住。

背景：音频与画面由本地 ComfyUI（MiniMax H3）生成，字幕与 BGM 在剪映剪辑。
剪映侧有硬上限（单轮 ≤10 个附件、需求 ≤2999 字符、字幕两行、尾卡与 BGM 时长），
这些问题如果等到 Stage 5 才暴露，前面每段 H3 的卡时已经花掉。

本脚本只读不写：
  1. 复用 check_shots.check()（含字幕文本/断行/语音锚点/镜头数校验）；
  2. 用「计划锚点 ÷ 变速倍率」推算变速后的语音时间，模拟出剪辑计划与 4 轮需求；
  3. 检查每轮字符数与附件数、尾卡时长与图片、BGM 是否找得到且够长、总长是否符合目标。

注意：第 2 步的「伪听写片段」只用于**出片前预估剪映接不接得住**，不是交付字幕时间轴。
H3 实际出声常明显晚于 audio_prompt 的计划锚点（12-19 实测最大偏差约 1.9s），
所以成片字幕必须由 `edit_plan.py` 读取变速后素材的 `fast_XX.asr.json`
做逐句字符级时间匹配（av_policy.subtitle_timeline_source = asr_measured），
严禁把本脚本推算的时间写进剪映需求。

用法：
  python pipeline/preflight.py <项目>/05_ComfyUI工作流/shots.json [--tail 2.0] [--target-total 45]
退出码：0 可出片（可含提示）；1 有错误，先修再出片。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import shot_spec
from check_shots import _anchors, _shot_seconds, check, report
from edit_plan import _find_bgm, _find_in_assets, build_plan
from jy_rounds import ATTACH_LIMIT, PROMPT_LIMIT, build_rounds

# 语速与变速联动.md 的默认锚点：仅在 audio_prompt 解析不出锚点时用于估算
DEFAULT_ANCHORS = [(0.4, 2.6), (2.9, 8.6), (8.8, 9.2)]
DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
TAIL_MIN = 2.0        # 尾卡两行字幕读完所需的下限
TAIL_HARD_MIN = 0.5   # 低于此值直接判错


def _planned_segments(shot: dict, factor: float) -> tuple[list[dict], bool]:
    """把计划锚点换算成「变速后」的伪听写片段；返回 (segments, 锚点是否与台词一一对应)。"""
    lines = [str(x).strip() for x in (shot.get("lines") or []) if str(x).strip()]
    if not lines:
        return [], True
    anchors = _anchors(shot.get("audio_prompt"))
    exact = len(anchors) == len(lines)
    if not exact:
        anchors = [DEFAULT_ANCHORS[min(i, len(DEFAULT_ANCHORS) - 1)] for i in range(len(lines))]
    segs = [
        {"start": round(start / factor, 3), "end": round(end / factor, 3), "text": text}
        for (start, end), text in zip(anchors, lines)
    ]
    return segs, exact


def _probe_seconds(path: Path) -> float | None:
    """读素材时长（只解析 ffmpeg 头信息，不解码）；失败返回 None，不让预检被环境卡住。

    不用 ffmpeg_path.probe_duration：它按视频流解码，BGM 这类纯音频文件读不出来。
    """
    try:
        from ffmpeg_path import find_ffmpeg

        exe = find_ffmpeg()
        if not exe:
            return None
        out = subprocess.run(
            [exe, "-hide_banner", "-i", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        m = DURATION_RE.search((out.stderr or "") + (out.stdout or ""))
        if not m:
            return None
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        return None


def _overlapping_subtitles(plan: dict) -> list[str]:
    """预演计划里原本会重叠、已被 edit_plan 按中点切分的字幕（R-SUB-01）。

    切分后剪映 / ASS 不会叠字，但说明句间静默偏紧，H3 也更容易多出人声，仍值得提示。
    """
    hits = []
    for adj in plan.get("subtitle_adjustments") or []:
        (a0, a1), (b0, b1) = adj["from"], adj["to"]
        hits.append(f"{adj['shot']}「{''.join(adj['lines'])}」{a0}–{a1}s → {b0}–{b1}s")
    return hits


def preflight(shots_path: Path, tail: float | None = None, target_total: float | None = None,
              *, include_rounds=True) -> dict:
    """返回 {errors, warnings, plan, rounds, bgm, tail_path, opening_path}；只读，不写任何文件。"""
    shots_path = Path(shots_path)
    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    if tail is None:
        from jy_rounds import preset
        tail = preset(data.get("edit_style"))["tail"]
    project = shots_path.resolve().parent.parent
    shots = data.get("shots") or []
    i2v = bool(shots) and all(str(s.get("first_frame") or "").strip() for s in shots)
    errors, warnings = check(data, i2v=i2v)
    empty = {"errors": errors, "warnings": warnings, "plan": None, "rounds": [],
             "bgm": None, "tail_path": None, "opening_path": None}

    if _shot_seconds(data.get("spec") or {}) <= 0:
        errors.append("spec 里算不出生成段时长（seconds 或 frames/fps），无法预演剪辑计划")
        return empty

    raw_factor = (data.get("speedup") or {}).get("factor")
    if not isinstance(raw_factor, (int, float)) or isinstance(raw_factor, bool) or not 1.0 <= float(raw_factor) <= 2.0:
        errors.append("speedup.factor 缺失或不在 [1.0, 2.0]，无法预演变速后的时间轴（老项目可先补 speedup）")
        return empty
    factor = float(raw_factor)
    durations, asr, estimated = {}, {}, []
    for shot in shots:
        sid = str(shot.get("id"))
        try:
            spec = shot_spec.resolve(shot, data["spec"])
        except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
            if not errors:
                errors.append(f"{sid} 无法解析镜长 {exc}")
            return empty
        durations[sid] = round(_shot_seconds(spec) / (1 if shot.get("broll") else factor), 4)
        segs, exact = _planned_segments(shot, factor)
        asr[sid] = segs
        if not exact:
            estimated.append(sid)
    if estimated:
        warnings.append(
            "以下镜头的语音锚点与台词对不上，字幕时间按默认锚点估算（出片后以变速后 ASR 为准）："
            + "、".join(estimated)
        )

    opening_cfg = data.get("opening_card") if isinstance(data.get("opening_card"), dict) else None
    opening_path = None
    if opening_cfg and opening_cfg.get("file"):
        opening_path = _find_in_assets(project, str(opening_cfg["file"]))
        if opening_path is None:
            warnings.append(
                f"片头静帧「{opening_cfg['file']}」在 02_素材 / 门店 shared_assets / _系列共享 里找不到，"
                "预演按无片头计算（edit_plan 实际会直接报错）"
            )
            opening_cfg = None

    tail_path = _find_in_assets(project, "门头尾卡*.jpg") if tail > 0 else None
    if tail > 0 and tail_path is None:
        warnings.append("找不到门头尾卡图（门头尾卡*.jpg），edit_plan 将不加尾卡；请放到 02_素材 或门店 shared_assets")

    try:
        plan = build_plan(data, durations, asr, tail_path.name if tail_path else None, tail,
                          opening_card=opening_cfg)
    except SystemExit as exc:
        errors.append(f"预演剪辑计划失败：{exc}")
        return empty

    fast_dir = project / "04_切片视频" / "fast"
    seg_files = [fast_dir / s["file"] for s in plan["segments"]]
    bgm = _find_bgm(project, data)
    display = str(data.get("project") or project.name)
    rounds = build_rounds(plan, display, seg_files, opening_path, tail_path, bgm) if include_rounds else []
    for r in rounds:
        if len(r["prompt"]) > PROMPT_LIMIT:
            warnings.append(f"{r['id']} 需求 {len(r['prompt'])} 字符，超过剪映上限 {PROMPT_LIMIT}，不影响 ffmpeg 成片")
        if len(r["attachments"]) > ATTACH_LIMIT:
            warnings.append(f"{r['id']} 附件 {len(r['attachments'])} 个，超过剪映上限 {ATTACH_LIMIT}，不影响 ffmpeg 成片")

    overlaps = _overlapping_subtitles(plan)
    if overlaps:
        warnings.append(
            "按计划锚点推算，以下字幕原本会贴在一起甚至重叠，edit_plan 已按中点切分（R-SUB-01；"
            "出片后以变速后 ASR 为准；要从源头避免需把句间静默拉宽到 ≥1.4s）：" + "；".join(overlaps)
        )

    total = plan["total"]
    if tail > 0:
        if tail < TAIL_HARD_MIN:
            errors.append(f"尾卡只有 {tail}s，短于 {TAIL_HARD_MIN}s，尾卡字幕读不完")
        elif tail < TAIL_MIN and len((plan.get("tail_card") or {}).get("subtitle") or []) > 1:
            warnings.append(f"尾卡 {tail}s 短于建议的 {TAIL_MIN}s，两行尾卡字幕可能读不完")

    if bgm is None:
        warnings.append("找不到 BGM_*.mp3，ffmpeg 成片将没有配乐；建议放到门店 shared_assets")
    else:
        bgm_seconds = _probe_seconds(bgm)
        if bgm_seconds is None:
            warnings.append(f"BGM「{bgm.name}」时长探测失败（ffmpeg 不可用或文件异常），请人工确认 ≥ {total:.2f}s")
        elif bgm_seconds < total:
            errors.append(f"BGM「{bgm.name}」只有 {bgm_seconds:.2f}s，短于成片 {total:.2f}s，会出现接缝")

    if target_total is not None and abs(total - target_total) > 0.05:
        body = sum(durations.values())
        opening_dur = 0.0
        if opening_cfg and str(opening_cfg.get("mode") or "overlay").strip().lower() == "prepend":
            opening_dur = float(opening_cfg.get("duration", 0.8))
        need_tail = target_total - opening_dur - body
        errors.append(
            f"预演总长 {total:.2f}s 与目标 {target_total:.2f}s 不符；"
            f"要达标，尾卡需 {need_tail:.3f}s（片头 {opening_dur:.2f}s + 正片 {body:.2f}s）"
        )

    import duration
    assessment = duration.preflight(project, plan)
    if assessment and assessment["status"] != "ok":
        messages = errors if assessment["status"] == "blocked" else warnings
        messages.append(assessment["message"])
    workload = {kind: [s["id"] for s in shots if bool(s.get("broll")) == local]
                for kind, local in (("h3", False), ("broll", True))}
    return {"errors": errors, "warnings": warnings, "plan": plan, "rounds": rounds, "workload": workload,
            "duration": assessment,
            "bgm": bgm, "tail_path": tail_path, "opening_path": opening_path}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="脚本/分镜阶段剪映可剪辑性预检（只读，不出片）")
    ap.add_argument("shots", help="shots.json 路径")
    ap.add_argument("--tail", type=float, default=None, help="门头尾卡时长（秒），0 表示不加尾卡")
    ap.add_argument("--target-total", type=float, default=None, help="目标成片总长（秒），用于反算尾卡")
    ap.add_argument("--jianying", action="store_true", help="同时估算可选剪映轮次的字符和附件上限")
    a = ap.parse_args()

    result = preflight(Path(a.shots), a.tail, a.target_total, include_rounds=a.jianying)
    plan, rounds = result["plan"], result["rounds"]
    if plan:
        print(f"[preflight] 预演总长 {plan['total']:.2f}s｜{len(plan['segments'])} 段｜"
              f"{len(plan['subtitles'])} 条字幕｜{len(plan['transitions'])} 处叠化｜"
              f"BGM 0–{plan['total']:.2f}s")
        work = result["workload"]
        print(f"[preflight] H3 {len(work['h3'])} 镜，实拍动效 {len(work['broll'])} 镜 {work['broll']}")
        for r in rounds:
            print(f"[preflight] {r['id']} {r['title']}：{len(r['prompt'])} 字符 / {len(r['attachments'])} 附件")
    report(result["errors"], result["warnings"], "[preflight]")
    sys.exit(1 if result["errors"] else 0)


if __name__ == "__main__":
    main()
