#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""剪映分轮需求：把「一次性大需求」拆成 4 个自洽小轮，每轮导出后本地验收再进下一轮。

依据（004 与 E-video 实测）：
- 一次性需求里剪映 Agent 只做了「落轨」，叠化、字幕、BGM 各返工一轮（004 共 6 轮）；
- 字号写相对描述不可靠：12 号字渲染在位但用户看不见，两行字幕要写死字号 20（下限 18）；
- BGM 不给附件会选错曲；回执标「未核实」，必须看导出成片本身。

轮次（id 固定，按内容有无跳过）：
  r01 new       画面骨架：素材落轨 + 段间叠化 + 片头静帧 + 门头尾卡（不加字幕/BGM）
  r02 followup  字号校准：只加 2 条最长字幕，字号写死
  r03 followup  字幕补齐：其余字幕 + 尾卡字幕，已有 2 条完全不动
  r04 followup  BGM：1 条连续铺满，附件同款曲
每轮 prompt 与附件在本地先按剪映 MCP 限制检查（≤2999 字符、≤10 个附件）。
"""
from __future__ import annotations

from pathlib import Path

PROMPT_LIMIT = 2999     # 剪映 MCP 按 Array.from 计字符；Python len(str) 同为按码点计
ATTACH_LIMIT = 10
FONT_SIZE = 20          # 720x1280 两行字幕推荐字号（12-19 字号 12 事故后固化）
FONT_MIN = 18
CHAR_PX = 75            # 字号 20 时导出画面上单字高约 75px
SUB_LINE_LIMIT = 8      # 每行最多汉字数
SUB_CENTER = 0.76       # 字幕块中心位于画面高度的比例
TRANSITION = 0.15
BGM_DB = -26
CALIBRATION_COUNT = 2


STYLES = {
    "ambient": (FONT_SIZE, BGM_DB, TRANSITION, 2.0, "舒缓治愈轻音乐，钢琴或木吉他，60–75 BPM", "舒缓"),
    "comedy": (21, -25, 0.10, 1.5, "俏皮拨弦，110–125 BPM", "快切，包袱后留白"),
    "vlog": (19, -24, 0.18, 2.0, "轻快木吉他，90–105 BPM", "自然跟拍"),
    "drama": (20, -28, 0.25, 2.5, "轻弦乐，70–85 BPM", "对话停顿与反应镜头"),
    "product": (21, -26, 0.12, 1.8, "轻电子节拍，95–110 BPM", "细节展示与重点定格"),
    # 卖点宣传高密度快切：小字置底不抢画面（行高仍满足 ≥60px 验收）、人声略提、配乐更清晰（2026-12-26 逐帧对比优化）
    "promo": (19, -20, 0.12, 1.5, "轻快明亮，95–110 BPM", "快切，卖点层层递进，句间不空档"),
}

STYLE_EXTRAS = {
    "promo": {"subtitle_center": 0.86, "voice_gain_db": 3.5},
}


def preset(name=None):
    key = name or "ambient"
    if key not in STYLES:
        raise ValueError(f"未知剪辑风格 {key}")
    data = dict(name=key, **dict(zip(("font","gain","transition","tail","music","rhythm"),STYLES[key])))
    data.update(STYLE_EXTRAS.get(key, {}))
    return data


def subtitle_style(plan=None) -> str:
    style = (plan or {}).get("style", {})
    size = style.get("font", FONT_SIZE)
    center = style.get("subtitle_center", SUB_CENTER)
    return (
        f"**字幕样式（写死，不按界面观感调）**：白色普通字体、不透明、无描边动效；**字号 {size}**"
        f"（剪映精修下限 {FONT_MIN}，禁止 12——12 号在导出画面里几乎看不见；ffmpeg 正式渲染按字体度量可到 15），"
        f"导出画面上单个汉字高约 {round(CHAR_PX * size / FONT_SIZE)} 像素；"
        f"每行最多 {SUB_LINE_LIMIT} 个汉字，文本框宽 ≤560 像素，左右距画面边缘各 ≥80 像素，首尾汉字不得被裁切；"
        f"水平居中，用「底部居中」位置预设，字幕块中心在画面高度 **{center:.0%}**，"
        f"不遮挡人脸、不放画面顶部；量程 -1~+1 时 `x=0, y={2*center-1:+.2f}`，量程 0~1 时 `x=0.5, y={center:.2f}`。"
        "禁用入场/退场/循环动画、花字、贴纸、字幕转场/特效/滤镜/蒙版。"
    )


def voice_rules() -> str:
    return (
        "**原声（最高优先级）**：各段对白是视频模型原生生成、口型已对齐，**保留全部原声与环境音**；"
        "禁止配音、TTS、朗读、变声、静音原声、自动音量、ducking、人声增强，不得移动对白位置。"
    )


def _sub_table(subs: list[dict]) -> str:
    rows = []
    for s in subs:
        first = s["lines"][0] if s["lines"] else ""
        second = "／".join(s["lines"][1:])
        rows.append(f"| {s['start']:.2f}–{s['end']:.2f} | {first} | {second} |")
    return "| 起止时间（秒） | 第一行 | 第二行 |\n|---|---|---|\n" + "\n".join(rows)


def pick_calibration(subs: list[dict], count: int = CALIBRATION_COUNT) -> list[dict]:
    """挑最长的几条做字号校准（最长的最容易被裁边），按时间顺序返回。"""
    ranked = sorted(subs, key=lambda s: (-sum(len(x) for x in s["lines"]), s["start"]))
    chosen = {id(s) for s in ranked[:count]}
    return [s for s in subs if id(s) in chosen]


def _skeleton_state(plan: dict) -> str:
    """描述 r01 之后工程里已有的画面骨架，供后续轮次写「保持不动」。"""
    parts = [f"{len(plan['segments'])} 段素材落轨"]
    if plan["transitions"]:
        parts.append(f"{len(plan['transitions'])} 处 {plan.get('style', {}).get('transition', TRANSITION):.2f}s 叠化")
    if plan.get("opening_card"):
        oc = plan["opening_card"]
        parts.append(f"片头静帧 {oc['start']:.2f}–{oc['end']:.2f}s")
    if plan.get("tail_card"):
        tc = plan["tail_card"]
        parts.append(f"门头尾卡 {tc['start']:.2f}–{tc['end']:.2f}s")
    return "、".join(parts)


def _opening_block(oc: dict | None) -> str:
    if not oc:
        return ""
    where = ("独立前置在主轨" if oc["mode"] == "prepend"
             else "作为画中画叠在 `fast_01.mp4` 开头（不拉长总时长、不动底层主视频与原声）")
    return (f"**片头门头静帧**：附件 `{oc['file']}` {where} **{oc['start']:.2f}–{oc['end']:.2f}s**，"
            "等比例铺满 720×1280、不裁切招牌文字、不加动画/特效/缩放。\n\n")


def _tail_block(tc: dict | None) -> str:
    if not tc:
        return ""
    return (
        f"**门头尾卡**：附件 `{tc['file']}` 作为静帧放主轨 **{tc['start']:.2f}–{tc['end']:.2f}s**，"
        "等比例铺满、不留黑边、不裁切招牌文字、不加动画/滤镜/缩放运动；"
        f"{tc['start']:.2f}s 处用 **{tc['dissolve']:.1f} 秒叠化**从最后一个视频画面过渡到尾卡，不经过黑场。"
        "**尾卡和最后一镜都不加淡出出场动画**（会导出球形收缩、细带和末尾回亮），最后一帧停在门头静帧上。\n\n"
    )


def _r01(plan: dict, name: str) -> str:
    seg_text = "，".join(f"`{s['file']}` 放 {s['start']:.2f}–{s['end']:.2f}s" for s in plan["segments"])
    points = " 与 ".join(f"**{t['time']:.2f}s**" for t in plan["transitions"]) or "（仅一段，无转场）"
    return (
        f"新建**竖版 9:16（720×1280 / 24fps）**工程「{name}」。**本轮只搭画面骨架**：素材落轨 + 段间叠化"
        f"{' + 片头静帧' if plan.get('opening_card') else ''}{' + 门头尾卡' if plan.get('tail_card') else ''}，"
        f"成片总长约 **{plan['total']:.2f}s**；**本轮不加任何字幕、文字、BGM**（后续轮次再加）。\n\n"
        f"**素材落轨**：{seg_text}。各段已是 720×1280/24fps，等比例铺满、不裁切、不加模糊背景、不非等比拉伸；"
        "按素材实际时长首尾相接，误差 ≤0.05s。\n\n"
        f"{_opening_block(plan.get('opening_card'))}"
        f"**转场**：{points} 处各用 **{plan.get('style', {}).get('transition', TRANSITION):.2f} 秒「叠化」（交叉溶解）**，画面不经过黑场，叠化不得让成片变短；"
        "禁止闪黑、马赛克、碎片、百叶窗、缩放、旋转等其它转场。音频交叉淡化若会切掉台词尾字，只叠化画面。\n\n"
        f"{_tail_block(plan.get('tail_card'))}"
        f"{voice_rules()}\n\n"
        "不加贴纸、滤镜、模板、logo、水印。完成后列出：各段与片头/尾卡起止时间、转场类型与时长、成片总长。"
        "**本轮不要导出**，我方会单独调用导出并逐帧核对。\n"
    )


def _r02(plan: dict, name: str, calib: list[dict]) -> str:
    return (
        f"**接着工程「{name}」继续**。工程现状：{_skeleton_state(plan)}，**全部保持不动**（不改时长、位置、转场、原声）。\n\n"
        f"**本轮只加 {len(calib)} 条字幕做字号校准**（其余字幕下一轮再补，本轮不要多加）。\n\n"
        f"{subtitle_style(plan)}\n\n{_sub_table(calib)}\n\n"
        "文字逐字与表格一致，不改写、不删字、不合并成一行；第二行为空即单行字幕。\n\n"
        f"{voice_rules()}\n\n"
        f"完成后列出：这 {len(calib)} 条字幕的起止时间、实际字号与位置参数。**本轮不要导出**。\n"
    )


def _r03(plan: dict, name: str, calib: list[dict], rest: list[dict]) -> str:
    tc = plan.get("tail_card") or {}
    total_subs = len(plan["subtitles"])
    kept = "、".join(f"{s['start']:.2f}s「{''.join(s['lines'])}」" for s in calib)
    body = (
        f"**接着工程「{name}」继续**。工程现状：{_skeleton_state(plan)}，以及已校准的 {len(calib)} 条字幕（{kept}），"
        "**全部保持不动**。\n\n"
    )
    if rest:
        last_end = plan["subtitles"][-1]["end"]
        body += (
            f"**本轮补齐其余 {len(rest)} 条字幕**，字号、字体、颜色、位置与已有 {len(calib)} 条**完全相同**。\n\n"
            f"{subtitle_style(plan)}\n\n{_sub_table(rest)}\n\n"
            f"文字逐字与表格一致；正片字幕共 {total_subs} 条（含已有 {len(calib)} 条），不要再多加；"
            f"最后一条 {last_end:.2f}s 结束{'，不跨进门头尾卡区间' if tc else ''}。\n\n"
        )
    if tc.get("subtitle"):
        body += (
            f"**尾卡字幕**：在尾卡区间 {tc['start']:.2f}–{tc['end']:.2f}s 加 1 条，文本逐字为「{'／'.join(tc['subtitle'])}」"
            f"（`／` 表示换行）；字号 {plan.get('style', {}).get('font', FONT_SIZE)}、白色普通字体、水平居中，放在画面高度约 {plan.get('style', {}).get('tail_center', .80):.0%}（招牌下方），"
            "不遮挡招牌文字、不加动画。这是台词之外的补充文案，不配语音。\n\n"
        )
    return body + f"{voice_rules()}\n\n完成后列出：全片字幕条数、每条起止时间、字号与位置。**本轮不要导出**。\n"


def _r04(plan: dict, name: str, bgm_name: str | None, has_subs: bool) -> str:
    total = plan["total"]
    if bgm_name:
        source = f"使用附件 `{bgm_name}`（本系列同一首曲子，**不要从素材库另选**）"
    else:
        source = "从剪映素材库选 1 条" + plan.get("style", preset())["music"]
    state = _skeleton_state(plan) + (f"、全部 {len(plan['subtitles'])} 条字幕" if has_subs else "")
    if (plan.get("tail_card") or {}).get("subtitle"):
        state += "、尾卡字幕"
    return (
        f"**接着工程「{name}」继续**。工程现状：{state}，**全部保持不动**。\n\n"
        f"**本轮只加 1 条 BGM**：{source}；**连续覆盖 0–{total:.2f}s**，不分段、不重起播、不换曲、不加第二条音乐；"
        f"音量约 **{plan.get('bgm', {}).get('volume_db', BGM_DB)}dB**，明显低于人声；不加 ducking / 自动音量，只在最后 0.4s 自然淡出；"
        "**总线峰值 ≤ -1.5dB**。\n\n"
        f"{voice_rules()}\n\n"
        "完成后列出：BGM 文件名、条数、起止区间与音量。**本轮不要导出**。\n"
    )


def _expect(plan: dict, subtitles: list[dict], tail_subtitle: bool, bgm: bool) -> dict:
    tc = plan.get("tail_card")
    return {
        "width": 720, "height": 1280, "fps": 24,
        "duration": plan["total"],
        "transitions": [t["time"] for t in plan["transitions"]],
        "subtitle_center": plan.get("style", {}).get("subtitle_center", SUB_CENTER),
        "tail_center": plan.get("style", {}).get("tail_center", .80),
        "tail": {"start": tc["start"], "end": tc["end"]} if tc else None,
        "subtitles": [{"start": s["start"], "end": s["end"], "text": "／".join(s["lines"])} for s in subtitles],
        "tail_subtitle": ({"start": tc["start"], "end": tc["end"], "text": "／".join(tc["subtitle"])}
                          if tail_subtitle and tc and tc.get("subtitle") else None),
        "bgm": bgm,
    }


def build_rounds(plan: dict, name: str, segment_files: list[Path], opening: Path | None,
                 tail: Path | None, bgm: Path | None) -> list[dict]:
    """返回各轮 {id, title, mode, prompt, attachments, expect}；expect 为该轮导出后应满足的累计状态。"""
    subs = plan["subtitles"]
    calib = pick_calibration(subs)
    rest = [s for s in subs if s not in calib]
    has_tail_sub = bool((plan.get("tail_card") or {}).get("subtitle"))
    r01_files = ([opening] if opening else []) + list(segment_files) + ([tail] if tail else [])
    rounds = [{
        "id": "r01", "title": "画面骨架", "mode": "new", "prompt": _r01(plan, name),
        "attachments": r01_files, "expect": _expect(plan, [], False, False),
    }]
    if calib:
        rounds.append({
            "id": "r02", "title": "字号校准", "mode": "followup", "prompt": _r02(plan, name, calib),
            "attachments": [], "expect": _expect(plan, calib, False, False),
        })
    if rest or has_tail_sub:
        rounds.append({
            "id": "r03", "title": "字幕补齐", "mode": "followup", "prompt": _r03(plan, name, calib, rest),
            "attachments": [], "expect": _expect(plan, subs, True, False),
        })
    rounds.append({
        "id": "r04", "title": "BGM", "mode": "followup",
        "prompt": _r04(plan, name, bgm.name if bgm else None, bool(subs)),
        "attachments": [bgm] if bgm else [], "expect": _expect(plan, subs, True, True),
    })
    return rounds


def check_limits(prompt: str, attachments: list[Path]) -> list[str]:
    """剪映 MCP 硬限制的本地预检；返回错误列表（空表示可提交）。"""
    errors = []
    if len(prompt) > PROMPT_LIMIT:
        errors.append(f"需求 {len(prompt)} 字符，超过剪映上限 {PROMPT_LIMIT}")
    if len(attachments) > ATTACH_LIMIT:
        errors.append(f"附件 {len(attachments)} 个，超过剪映上限 {ATTACH_LIMIT}")
    missing = [str(p) for p in attachments if not Path(p).is_file()]
    if missing:
        errors.append(f"附件不存在：{missing}")
    return errors
