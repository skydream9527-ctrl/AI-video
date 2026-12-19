#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 shots.json + 变速后素材的实际时长 + 听写结果，自动算出剪辑计划并生成剪映需求。

叠化点、字幕时间、BGM 区间、尾卡区间以前都是手算后写进剪辑需求，改一次变速倍率就要
整表重算；本脚本从实测数据出发一次算完，是这些数字的唯一来源。

用法：
  python pipeline/edit_plan.py <项目>/05_ComfyUI工作流/shots.json [--tail 2.0]
前置条件：已跑过 bridge.py run-project（或 local_speedup.py + qa_shot.py），
  <项目>/04_切片视频/fast/fast_01..NN.mp4 与 <项目>/03_分镜/qa/fast_01..NN.asr.json 齐备。
产物（写入 <项目>/06_剪映工程/，与项目目录骨架一致）：
  edit_plan.json          剪辑计划（时间线、转场、字幕、BGM、尾卡）
  剪辑需求.md            给剪映 Agent 的首轮需求文档（旧版自动归档为 剪辑需求_00X.md）
  jianying_request.json  首轮请求（prompt 即上面的文档，attachments 为素材绝对路径）
BGM 查找顺序：本项目 02_素材/BGM_*.mp3 → 系列共享 视频项目/_系列共享/BGM_*.mp3。
shots.json 可选顶层 tail_subtitle：尾卡静帧上的文字轨字幕（承接「金句移到尾卡」创作规则）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from ffmpeg_path import probe_duration, require_ffmpeg
from qa_shot import match_lines

TRANSITION = 0.15    # 段间叠化时长（秒）
TAIL_DISSOLVE = 0.3  # 尾卡入场叠化时长（秒）
SUB_PAD = 0.2        # 字幕比语音提前/延后的余量（秒）
BGM_DB = -26
LINE_LIMIT = 8       # 字幕每行最多汉字数
PUNCT = "，。！？；：、,.!?;:"


def wrap_line(text: str, limit: int = LINE_LIMIT) -> list[str]:
    """按标点断行，每行不超过 limit 个字；超过上限的长句尽量均分成几行。"""
    pieces = []
    for chunk in re.findall(rf"[^{PUNCT}]+[{PUNCT}]?", str(text).strip()):
        while len(chunk) > limit:
            parts = -(-len(chunk) // limit)
            size = len(chunk) // parts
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


def _find_bgm(project: Path) -> Path | None:
    """BGM 查找顺序：本项目 02_素材 → 门店 shared_assets → 旧系列 _系列共享。"""
    return _find_in_assets(project, "BGM_*.mp3")


def _next_round(out_dir: Path) -> int:
    """同日多次生成时轮次递增：扫描已归档的 剪辑需求_00X.md 与现有 jianying_request.json。"""
    n = 1
    if (out_dir / "jianying_request.json").is_file():
        try:
            req = json.loads((out_dir / "jianying_request.json").read_text(encoding="utf-8-sig"))
            m = re.search(r"-(\d+)$", str(req.get("requestId", "")))
            if m:
                n = int(m.group(1)) + 1
        except Exception:
            n = 2
    for p in out_dir.glob("剪辑需求_*.md"):
        m = re.search(r"_(\d+)\.md$", p.name)
        if m:
            n = max(n, int(m.group(1)) + 1)
    return n


def build_plan(data: dict, durations: dict, asr: dict, tail_file: str | None,
               tail_duration: float = 2.0, opening_card: dict | None = None) -> dict:
    """data 为 shots.json；durations 为 {镜头 id: 变速后时长}；asr 为 {镜头 id: 听写片段列表}。"""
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
        segments.append({"id": shot["id"], "file": f"fast_{i:02d}.mp4", "start": round(t, 3),
                        "end": round(t + d, 3), "duration": d})
        lines = [str(x) for x in shot.get("lines") or []]
        if lines:
            m = match_lines(lines, asr[shot["id"]])
            missing = [x["line"] for x in m["matches"] if not x["matched"]]
            if missing:
                raise SystemExit(f"[edit_plan] {shot['id']} 的台词没有对上听写结果：{missing}")
            for x in m["matches"]:
                start = t + max(x["start"] - SUB_PAD, 0)
                end = t + min(x["end"] + SUB_PAD, d)
                subtitles.append({"shot": shot["id"], "start": round(start, 3), "end": round(end, 3),
                                  "lines": wrap_line(x["line"])})
        t += d
        if i < len(shots):
            transitions.append({"time": round(t, 3), "duration": TRANSITION})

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
        "opening_card": opening,
        "segments": segments,
        "transitions": transitions,
        "subtitles": subtitles,
        "bgm": {"start": 0, "end": total, "volume_db": BGM_DB, "fade_out": 0.4},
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
                f"`fast_01.mp4` 开头 **{opening_card['start']:.2f}–{opening_card['end']:.2f}s**"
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
                "白色普通字体、水平居中，放在画面高度约 60% 处（招牌下方），不遮挡招牌文字；"
                "不加动画/花字/描边动效。这是台词之外的补充文案，不配语音。\n\n"
            )
        last_rule = f"最后一条 {plan['subtitles'][-1]['end']:.1f}s 结束，**不跨进门头尾卡区间**。" if plan["subtitles"] else ""
    else:
        opening = f"按顺序拼接 {n} 段素材，成片总长约 **{total:.2f} 秒**。"
        tail_block = ""
        last_rule = ""
    points = " 与 ".join(f"**{tr['time']:.2f}s**" for tr in plan["transitions"]) or "（仅一段，无转场）"
    subs = plan["subtitles"]
    if subs:
        table = "\n".join(f"| {s['start']:.1f}–{s['end']:.1f} | {'／'.join(s['lines'])} |" for s in subs)
        sub_block = (
            f"**字幕（{len(subs)} 条，必须加在剪映文字轨并随本轮导出）**：按台词原文逐字添加，白色普通字体、不透明、无描边动效；\n"
            "- 字号以**导出画面**为准：单个汉字宽约 **40–46 像素**（720×1280），若工具用字号数值，建议 14–16；不要以界面数值为准。\n"
            f"- 文本框宽度为画面宽度的 **70%**，开启自动换行，**每行最多 {LINE_LIMIT} 个汉字**，字幕左右距画面边缘各 ≥80 像素，首尾汉字不得被裁切。\n"
            "- 位置：水平居中；用剪映「底部居中 / 下对齐」位置预设；字幕块中心位于画面高度 **76%** 处，整体落在 **70%–82%** 区间"
            "（画面下方 1/4），不遮挡人脸。**不要放在画面顶部**；若只有坐标参数，用归一化值：量程 -1~+1 时 `x=0, y=+0.52`，"
            "量程 0~1 时 `x=0.5, y=0.76`。\n"
            "- 禁用「动画」面板的入场/退场/循环预设、花字、贴纸、描边动效、字幕转场/特效/滤镜/蒙版；只允许不透明度淡入淡出。\n\n"
            f"**字幕时间已按各段实测语音对齐**，`／` 表示换行：\n\n| 起止时间 | 字幕文本 |\n|---|---|\n{table}\n\n"
            f"每行文字必须逐字与台词一致，不得改写、删字或合并成一行；{last_rule}\n\n"
        )
    else:
        sub_block = ""
    if bgm_file:
        bgm_source = f"**沿用本系列同一首曲子**（附件 `{bgm_file}`，可直接导入），不上第二条"
    else:
        bgm_source = "**沿用本系列同一首曲子**，不上第二条"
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
    summary_items.append(f"BGM `{bgm_file or '沿用同系列'} (0–{total:.2f}s, {BGM_DB}dB)`")
    summary_line = "**本轮规格速览**：" + " ｜ ".join(summary_items) + "。\n\n"
    return (
        f"新建**竖版 9:16（720×1280）**工程「{name}」，{opening}\n\n"
        f"{summary_line}"
        f"{opening_card_block}"
        f"**素材与缩放**：{seg_text}。\n"
        "各段素材已是 720×1280 / 24fps，**等比例铺满画面、不加模糊背景、不裁切、不非等比拉伸**；"
        "以素材实际时长首尾相接为准，误差不超过 0.05s。画面轨道除转场、片头静帧、尾卡外不改动。\n\n"
        f"**转场**：{points} 处各用 **{TRANSITION:.2f} 秒「叠化」（交叉溶解）**，画面不经过黑场；叠化不得让成片变短。"
        "禁止闪黑、马赛克、碎片/网格溶解、百叶窗、缩放、旋转以及任何其它转场。"
        "衔接处音频做 0.15s 交叉淡化，**不得切掉任何一句台词的尾字**；若交叉淡化会切字，只对画面叠化、音频不做淡化。\n\n"
        f"**原声（最高优先级）**：各段自带中文对白是视频模型（MiniMax H3）原生生成、口型与语音已对齐，"
        f"{speed_note}"
        "**保留全部原声与环境音，禁止配音、TTS、朗读、变声、替换人声、静音主视频原声、自动音量、ducking、人声增强**，"
        "不得在时间线上改动对白位置。\n\n"
        f"{sub_block}"
        f"**BGM（必须随本轮导出）**：只选 **1 条**舒缓治愈轻音乐（钢琴 / 木吉他 / 轻氛围，BPM 60–75），"
        f"为与同系列前几条保持一致，{bgm_source}；"
        f"**这条连续覆盖 0–{total:.2f}s**，不分段、不重起播、不换曲、不加第二段音乐；"
        f"**音量约 {BGM_DB}dB，比常规再小一点**，明显低于人声，只为保持全片氛围一致；"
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
    ap = argparse.ArgumentParser(description="shots.json + 实测时长 + 听写 -> 剪辑计划与剪映需求")
    ap.add_argument("shots", help="shots.json 路径")
    ap.add_argument("--tail", type=float, default=2.0, help="门头尾卡时长（秒），0 表示不加尾卡")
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
    durations, asr = {}, {}
    for i, shot in enumerate(data["shots"], 1):
        fast = fast_dir / f"fast_{i:02d}.mp4"
        if not fast.is_file():
            raise SystemExit(f"[edit_plan] 缺少变速素材 {fast}，先运行 bridge.py run-project")
        asr_file = qa_dir / f"fast_{i:02d}.asr.json"
        if not asr_file.is_file():
            raise SystemExit(f"[edit_plan] 缺少变速后听写结果 {asr_file}，先运行 bridge.py run-project 或 qa_shot.py")
        qa = json.loads(asr_file.read_text(encoding="utf-8-sig"))
        asr[shot["id"]] = qa["segments"]
        # 复用 qa_shot 已实测的时长（mtime 不早于素材才可信），避免重复全量解码
        d = qa.get("duration")
        if isinstance(d, (int, float)) and d > 0 and asr_file.stat().st_mtime >= fast.stat().st_mtime:
            durations[shot["id"]] = float(d)
        else:
            ffmpeg = ffmpeg or require_ffmpeg()
            durations[shot["id"]] = probe_duration(ffmpeg, fast)

    tail = _find_in_assets(project, "门头尾卡*.jpg") if a.tail > 0 else None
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

    bgm = _find_bgm(project)
    if bgm is None:
        print("[edit_plan] 提示: 本项目与共享素材目录都没有 BGM_*.mp3，剪辑需求将不附 BGM 文件，"
              "「沿用同一首曲子」需人工确认", flush=True)
    plan = build_plan(data, durations, asr, tail.name if tail else None, a.tail, opening_card=opening_cfg)
    name = re.sub(r"^\d+_", "", project.name)
    md = render_markdown(plan, name, f"final_{name}_720P.mp4", bgm.name if bgm else None)

    attachments = [fast_dir / s["file"] for s in plan["segments"]]
    if opening_path:
        attachments.insert(0, opening_path)
    if tail:
        attachments.append(tail)
    if bgm:
        attachments.append(bgm)
    out_dir.mkdir(parents=True, exist_ok=True)
    round_no = _next_round(out_dir)
    # 旧轮次留档：覆盖前把上一版剪辑需求归档为 剪辑需求_00X.md（提示词规范的留档纪律）
    prev_md = out_dir / "剪辑需求.md"
    if prev_md.is_file():
        archive = out_dir / f"剪辑需求_{round_no - 1:03d}.md"
        if not archive.exists():
            prev_md.replace(archive)
            print(f"[edit_plan] 上一版剪辑需求已归档 -> {archive.name}")
    request = {
        "kind": "editor",
        "name": name,
        "taskPhase": "execute",
        "requestId": f"edit-{date.today().strftime('%Y%m%d')}-{round_no:03d}",
        "prompt": md,
        "attachments": [p.as_posix() for p in attachments],
    }
    (out_dir / "edit_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    prev_md.write_text(md, encoding="utf-8")
    (out_dir / "jianying_request.json").write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[edit_plan] 成片约 {plan['total']:.2f}s，{len(plan['subtitles'])} 条字幕，"
          f"第 {round_no:03d} 轮 -> {out_dir}")


if __name__ == "__main__":
    main()
