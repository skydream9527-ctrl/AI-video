#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shots.json 校验：在提交 ComfyUI 之前拦截会让 H3 白跑或让成片漂移的配置错误。

用法：
  python pipeline/check_shots.py <项目>/05_ComfyUI工作流/shots.json [--i2v]
build_workflows.py 与 bridge.py run-project 生成工作流前会自动调用同一套校验。

check() 返回 (errors, warnings)：errors 非空时不应继续出片；warnings 只提示。
check() 末尾再跑 rules.run("shots")（v3 规则即代码）。
check() 内含 check_editability()：字幕文本是否与 H3 出声一致、字幕是否两行内、
语音锚点是否压到片尾衔接处、镜头数是否超出剪映单轮附件上限。
路径/时长类检查（BGM、片头尾卡图、总长）见 pipeline/preflight.py。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import rules
import shot_spec
from jy_rounds import ATTACH_LIMIT, SUB_LINE_LIMIT
from overrides import validate_subtitle_timing

# 语速铁律：生成阶段不得写加速表述，快节奏只靠 local_speedup.py
SPEED_WORDS = ("faster", "fast pace", "brisk pace", "quick pace", "speed up",
               "语速加快", "加快语速", "语速快", "说得快", "快一点说", "快速说")
LINE_SOFT_LIMIT = 12  # 1.7x 下每句台词建议不超过的汉字数
LINE_HARD_LIMIT = 14
# 剪映侧硬约束（附件/每行字数与 jy_rounds.py 同源，避免两处口径漂移）
SUB_MAX_LINES = 2       # 剪映字幕表只有两列，字号按两行校准
TAIL_RESERVE = 0.9      # 生成段末尾留给尾音与 0.15s 叠化的安全区
FIRST_LINE_MIN_START = 0.4
MIN_GAP = 0.2           # 句间最小静默
ANCHOR_RE = re.compile(
    r"beginning around\s*(\d+(?:\.\d+)?)\s*s\s*and finishing before\s*(\d+(?:\.\d+)?)\s*s",
    re.IGNORECASE,
)
# 门头递进铁律：第一镜必须交代门头/环境，不许开场直接切店内深处
OPENING_WORDS = ("storefront", "entrance", "exterior", "facade", "signboard", "doorway",
                 "门头", "门牌", "招牌", "门口", "店外", "门面", "环境")


def speech_chars(text: str) -> int:
    """台词有效字数：只数汉字、字母、数字，不计标点与空白。"""
    return len(re.sub(r"[^\w]", "", text))


def _has_speed_word(text: str) -> str | None:
    low = str(text or "").lower()
    for word in SPEED_WORDS:
        if word in low:
            return word
    return None


def _subtitle_lines(text: str) -> list[str]:
    """按剪映字幕口径断行；与 edit_plan.wrap_line 同源（延迟导入，避免两处断行口径漂移）。"""
    from edit_plan import wrap_line

    return wrap_line(text, SUB_LINE_LIMIT)


def _sub_pad() -> float:
    """字幕相对语音的提前/延后余量（秒），与 edit_plan.SUB_PAD 同源。"""
    from edit_plan import SUB_PAD

    return SUB_PAD


def _anchors(audio_prompt: str) -> list[tuple[float, float]]:
    """取 audio_prompt 里的计划语音时间锚点；编译模板形如
    beginning around 0.4s and finishing before 2.6s。"""
    return [(float(a), float(b)) for a, b in ANCHOR_RE.findall(str(audio_prompt or ""))]


def _shot_seconds(spec: dict) -> float:
    """生成段时长：优先 spec.seconds，否则 frames / fps；算不出返回 0。"""
    sec = spec.get("seconds")
    if isinstance(sec, (int, float)) and not isinstance(sec, bool) and sec > 0:
        return float(sec)
    frames, fps = spec.get("frames"), spec.get("fps")
    if isinstance(frames, int) and isinstance(fps, int) and fps > 0:
        return frames / fps
    return 0.0


def _effective_seconds(shot, spec):
    try:
        return _shot_seconds(shot_spec.resolve(shot, spec))
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return _shot_seconds(shot) or _shot_seconds(spec)


def short_single_line(shot: dict) -> bool:
    lines = shot.get("lines") or []
    return not shot.get("no_dialogue") and len(lines) == 1 and 1 <= speech_chars(str(lines[0])) <= 6


def long_silent_tail(shot: dict, spec: dict) -> float:
    """仅旧格式把时间锚点送进 H3。新格式的 audio_prompt 只用于剪辑预演。"""
    if shot.get("h3_prompt") or not short_single_line(shot):
        return 0.0
    anchors = _anchors(shot.get("audio_prompt"))
    if len(anchors) != 1 or not 0 <= anchors[0][0] < anchors[0][1]:
        return 0.0
    tail = _effective_seconds(shot, spec) - anchors[0][1]
    return tail if tail >= 6 else 0.0


def check_editability(data: dict) -> tuple[list[str], list[str]]:
    """剪映可剪辑性预检（纯数据，不碰文件系统）。

    音频与画面由本地 H3 生成、字幕与 BGM 在剪映剪辑，而剪映有硬约束：字幕两行、
    r01 附件 ≤ATTACH_LIMIT、语音不能压到片尾衔接处。这些问题等到 Stage 5 才暴露时，
    每段 H3 的卡时已经花掉，所以在出片前先拦。
    """
    errors: list[str] = []
    warnings: list[str] = []
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        return errors, warnings

    opening = 1 if isinstance(data.get("opening_card"), dict) and data["opening_card"].get("file") else 0
    budget = ATTACH_LIMIT - opening - 1  # 尾卡按 edit_plan 默认 --tail 2.0 计
    if len(shots) > budget:
        warnings.append(
            f"镜头数 {len(shots)} 超出剪映单轮附件预算：r01 附件 = 片头 {opening} + 段 {len(shots)} + 尾卡 1 "
            f"> {ATTACH_LIMIT}（最多 {budget} 段）；不影响 ffmpeg 成片，若要用剪映分轮精修需减少镜头或拆成两集"
        )


    speedup = data.get("speedup") or {}
    raw_factor = speedup.get("factor")
    factor = float(raw_factor) if isinstance(raw_factor, (int, float)) and not isinstance(raw_factor, bool) else 1.0
    # 相邻两句的字幕各向前后留 SUB_PAD，变速后仍不重叠所需的生成段静默
    need_gap = max(MIN_GAP, 2 * _sub_pad() * factor)

    for shot in shots:
        sid = str(shot.get("id") or "<无 id>")
        if shot.get("visual_check") and not shot.get("h3_prompt"):
            errors.append(f"{sid}: visual_check 缺少 MiniMax H3 动作提示词")
        if shot.get("visual_check") and shot.get("broll"):
            errors.append(f"{sid}: 需要 H3 动作复核的镜头不能降为静音照片动效")
        lines = [str(x).strip() for x in (shot.get("lines") or []) if str(x).strip()]
        audio = str(shot.get("audio_prompt") or "")
        if shot.get("no_dialogue") is True and lines:
            errors.append(f"{sid}: no_dialogue=true 却仍有 lines，字幕与「无台词」设定矛盾")
        if not lines:
            if shot.get("no_dialogue") is not True:
                warnings.append(
                    f"{sid}: 无台词镜请显式标注 no_dialogue: true"
                    "（剪映侧不产生字幕，会拉长无字幕区间）"
                )
            continue

        for line in lines:
            if line not in audio:
                errors.append(
                    f"{sid}: 台词「{line}」没有逐字出现在 audio_prompt，剪映字幕可能与 H3 实际出声不一致"
                )
            wrapped = _subtitle_lines(line)
            if len(wrapped) > SUB_MAX_LINES:
                errors.append(
                    f"{sid}: 台词「{line}」按每行 {SUB_LINE_LIMIT} 字断行后是 {len(wrapped)} 行"
                    f"（{'／'.join(wrapped)}），剪映字幕表与字号校准只支持 {SUB_MAX_LINES} 行；"
                    "请精简台词或调整标点"
                )

        anchors = _anchors(audio)
        if not anchors:
            warnings.append(
                f"{sid}: audio_prompt 没有可解析的时间锚点（beginning around X s and finishing before Y s），"
                "无法预检语音是否压到片尾衔接处"
            )
            continue
        if len(anchors) != len(lines):
            warnings.append(f"{sid}: audio_prompt 有 {len(anchors)} 个时间锚点，lines 有 {len(lines)} 句，应一一对应")
        for i, (start, end) in enumerate(anchors, 1):
            if end <= start:
                errors.append(f"{sid}: 第 {i} 句锚点起点 {start}s 不早于终点 {end}s")
        for i in range(1, len(anchors)):
            prev_end, cur_start = anchors[i - 1][1], anchors[i][0]
            gap = cur_start - prev_end
            if gap < 0:
                errors.append(
                    f"{sid}: 第 {i} 句终点 {prev_end}s 与第 {i + 1} 句起点 {cur_start}s 重叠，句间必须留静默"
                )
            elif gap < need_gap:
                warnings.append(
                    f"{sid}: 第 {i} 与第 {i + 1} 句只隔 {gap:.2f}s，变速 {factor}x 后字幕前后各留 "
                    f"{_sub_pad()}s 会贴在一起甚至重叠（需 ≥{need_gap:.2f}s）；H3 也容易在句间多出含混人声"
                )
        if anchors[0][0] < FIRST_LINE_MIN_START:
            warnings.append(
                f"{sid}: 首句起点 {anchors[0][0]}s 早于 {FIRST_LINE_MIN_START}s，开场衔接可能切到第一个字"
            )
        seconds = _effective_seconds(shot, data.get("spec") or {})
        tail_limit = seconds - TAIL_RESERVE
        if seconds > 0 and anchors[-1][1] > tail_limit:
            errors.append(
                f"{sid}: 尾句锚点终点 {anchors[-1][1]}s 超过片尾安全线 {tail_limit:.2f}s"
                f"（生成段 {seconds}s − {TAIL_RESERVE}s 尾音/叠化预留），叠化会切掉尾字"
            )
    return errors, warnings


def check_av_cast(data: dict) -> tuple[list[str], list[str]]:
    """视听分工与角色一致性校验（声明了 cast_policy / av_policy 的项目才启用）。

    用户 2026-12-19 明确的四条底线：
      1. 画面与人物对白在 MiniMax H3 里一次生成，禁止 TTS / 配音 / 后期替换人声；
      2. H3 生成段不配字幕、不配 BGM，字幕与统一 BGM 只在剪映加，字幕时间轴取 ASR 实测；
      3. 每段画面人数严格一致：1 个外星人 + 1 个地球人类，仅白名单镜头多 1 名技师；
      4. 不该出现服务人员的镜头不得有店员/接待/背景路人，外星人的角要明显、人类造型不变。

    cast_policy / av_policy 缺省时静默跳过，保证老项目（无该字段）行为不变。
    """
    errors: list[str] = []
    warnings: list[str] = []
    cast = data.get("cast_policy")
    av = data.get("av_policy")
    if not isinstance(cast, dict) and not isinstance(av, dict):
        return errors, warnings

    shots = data.get("shots") or []
    characters = data.get("characters") or {}

    if isinstance(av, dict):
        if str(av.get("generator") or "") != "MiniMaxH3ImageToVideo":
            errors.append("av_policy.generator 必须是 MiniMaxH3ImageToVideo（画面与对白同源生成）")
        if str(av.get("subtitle_timeline_source") or "") != "asr_measured":
            errors.append("av_policy.subtitle_timeline_source 必须为 asr_measured："
                          "剪映字幕时间轴只能由变速后素材的 ASR 实测语音时间匹配，不能用预排锚点推算")
        jy_only = set(str(x) for x in (av.get("jianying_only") or []))
        if not {"subtitles", "bgm"} <= jy_only:
            errors.append("av_policy.jianying_only 必须同时含 subtitles 与 bgm（H3 侧不配字幕/BGM）")

    # 老项目无 cast_policy 时只做 av_policy 检查
    if not isinstance(cast, dict):
        return errors, warnings

    therapist_shots = set(str(x) for x in (cast.get("therapist_shots") or []))
    ids = {str(s.get("id")) for s in shots}
    extra = therapist_shots - ids
    if extra:
        errors.append(f"cast_policy.therapist_shots 含不存在的镜头 id: {sorted(extra)}")
    base = [str(x) for x in (cast.get("base_cast") or [])]
    if base != ["alien_guest", "regular_guest"]:
        errors.append("cast_policy.base_cast 必须是 ['alien_guest', 'regular_guest']（1 外星人 + 1 地球人类）")
    for cid in base:
        if cid not in characters:
            errors.append(f"cast_policy.base_cast 引用了 characters 里不存在的角色 {cid}")
    if "front_desk" in characters:
        errors.append("characters 仍含 front_desk（前台店员/服务员）：不该出现服务人员的镜头不得出现该角色")
    therapist_desc = str(characters.get("therapist") or "")
    if therapist_desc and "silent" not in therapist_desc.lower():
        errors.append("characters.therapist 必须明确 silent（技师不出声、不成为第三个说话人）")
    alien_desc = str(characters.get("alien_guest") or "")
    if alien_desc and not all(w in alien_desc for w in ("PROMINENT", "HORNS")):
        warnings.append("characters.alien_guest 未强调醒目长角，外星人特征可能不够明显")
    anchor2, anchor3 = str(cast.get("frame_anchor_two") or ""), str(cast.get("frame_anchor_three") or "")
    if not anchor2 or not anchor3:
        errors.append("cast_policy 缺少 frame_anchor_two / frame_anchor_three（每段必须写死人数锚）")

    for shot in shots:
        sid = str(shot.get("id") or "<无 id>")
        is_therapist = sid in therapist_shots
        want = 3 if is_therapist else 2
        anchor = anchor3 if is_therapist else anchor2
        declared = shot.get("cast") or {}
        if not isinstance(declared, dict) or not declared:
            errors.append(f"{sid}: 缺少 cast（必须逐镜声明 alien_guest / regular_guest / therapist / total_people）")
        else:
            for key, value in (("alien_guest", 1), ("regular_guest", 1),
                               ("therapist", 1 if is_therapist else 0), ("total_people", want)):
                if declared.get(key) != value:
                    errors.append(f"{sid}: cast.{key} 应为 {value}，当前 {declared.get(key)!r}（角色数量不一致）")

        motion, kf = str(shot.get("motion_prompt") or ""), str(shot.get("kf_prompt") or "")
        for key, text in (("motion_prompt", motion), ("kf_prompt", kf)):
            if anchor and anchor not in text:
                errors.append(f"{sid}: {key} 缺少逐字人数锚（{want} 人版），画面可能多出人")
            wrong = anchor2 if is_therapist else anchor3
            if wrong and wrong in text:
                errors.append(f"{sid}: {key} 用错了人数锚（应为 {want} 人版）")
            # 基础两名角色每段逐字一致；技师描述只在白名单镜头出现，其它镜头不得出现
            for cid in base:
                desc = str(characters.get(cid) or "").strip()
                if desc and desc not in text:
                    errors.append(f"{sid}: {key} 未逐字包含 characters.{cid}，角色造型会漂移")
            tdesc = str(characters.get("therapist") or "").strip()
            if is_therapist and tdesc and tdesc not in text:
                errors.append(f"{sid}: {key} 未逐字包含 characters.therapist，技师造型会漂移")
            if not is_therapist and tdesc and tdesc in text:
                errors.append(f"{sid}: {key} 含技师角色描述，但该镜头不该出现服务人员")
            if not is_therapist and re.search(r"\b(one|two|another)\s+(silent\s+)?(therapist|attendant|"
                                              r"receptionist|staff member|waiter)\b", text, re.IGNORECASE):
                errors.append(f"{sid}: {key} 出现了不该有的服务人员（仅 {sorted(therapist_shots)} 允许技师）")
        if is_therapist and "therapist" not in motion.lower():
            errors.append(f"{sid}: 技师白名单镜头的 motion_prompt 未出现 therapist")

        # H3 侧不得出现「加字幕/配音/加 BGM」的肯定式指令；否定式（no voice-over 等）是必须保留的
        audio = str(shot.get("audio_prompt") or "")
        joined = motion + "\n" + audio
        for phrase in ("use TTS", "text-to-speech", "dub the", "replace the voice", "add subtitles",
                       "burn in subtitles", "add background music", "配音", "后期配音"):
            if phrase.lower() in joined.lower():
                errors.append(f"{sid}: 提示词含「{phrase}」，违反 H3 原生出声 / 字幕 BGM 只在剪映的底线")
        for sub in shot.get("subtitle") or []:
            if str(sub.get("time") or "").startswith("TODO"):
                errors.append(f"{sid}: subtitle[].time 仍是 TODO 占位，应指向 ASR 实测剪辑计划")
    return errors, warnings


def check(data: dict, i2v: bool = False, need_speedup: bool = True,
          *, only: list[str] | None = None) -> tuple[list[str], list[str]]:
    """need_speedup=False 时用于只生成工作流、不做变速的场合（如老项目）。"""
    errors: list[str] = []
    warnings: list[str] = []

    spec = data.get("spec") or {}
    frames = spec.get("frames")
    if type(frames) is not int or frames <= 0 or frames % 17 != 5:
        errors.append(f"spec.frames 必须落在 17k+5 网格，当前 {frames!r}")
    for key in ("width", "height", "fps", "steps"):
        val = spec.get(key)
        if type(val) is not int or val <= 0:
            errors.append(f"spec.{key} 必须是正整数，当前 {val!r}")

    if (type(frames) is int and type(spec.get("fps")) is int and spec["fps"] > 0
            and "seconds" in spec and (type(spec["seconds"]) not in (int, float)
            or not abs(spec["seconds"] - frames / spec["fps"]) <= 0.0005)):
        errors.append("spec.seconds 与 frames/fps 冲突")
    speedup = data.get("speedup") or {}
    factor = speedup.get("factor")
    if need_speedup and (not isinstance(factor, (int, float)) or isinstance(factor, bool)
                         or not 1.0 <= factor <= 2.0):
        errors.append(f"speedup.factor 必须落在 [1.0, 2.0]，当前 {factor!r}")
    method = speedup.get("method")
    if (isinstance(method, str) and isinstance(factor, (int, float))
            and abs(factor - 1.0) > 1e-6 and f"/{factor}" not in method):
        warnings.append(f"speedup.method 写的是「{method}」，与 speedup.factor={factor} 不一致")

    # 叙事模板：默认兼容旧项目 storefront_progressive；设为 hook_first / ip_series / ambient_showcase 时放开门头开场约束
    template = str(data.get("narrative_template") or "").strip()
    require_storefront = data.get("require_storefront_opening")
    if require_storefront is None:
        require_storefront = template in ("", "storefront_progressive")

    from fact_review import declared, normalized
    # 事实边界：可选顶层 fact_guardrails.forbidden_claims（禁止出现在台词/尾卡中的未证实承诺词）
    guardrails = data.get("fact_guardrails") or {}
    forbidden_claims = [
        str(x).strip() for x in (guardrails.get("forbidden_claims") or []) if str(x).strip()
    ]
    tail_sub = str(data.get("tail_subtitle") or "")
    for claim in forbidden_claims:
        if normalized(claim) and normalized(claim) in normalized(tail_sub):
            errors.append(f"tail_subtitle 触发事实边界禁词「{claim}」")

    style = str(data.get("style") or "").strip()
    if not style:
        errors.append("缺少 style（风格基线），各段画面风格会不一致")
    characters = data.get("characters") or {}
    for cid, desc in characters.items():
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"characters.{cid} 必须是非空字符串")

    word = _has_speed_word(data.get("dialogue_style"))
    if word:
        warnings.append(f"dialogue_style 含「{word}」，生成阶段应保持正常语速（禁止二次提速）")

    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        return errors + ["shots 必须是非空数组"], warnings

    seen: set[str] = set()
    names = set()
    for pos, shot in enumerate(shots):
        sid = str(shot.get("id") or "<无 id>")
        if sid in seen:
            errors.append(f"镜头 id 重复: {sid}")
        seen.add(sid)
        if (type(frames) is int and type(spec.get("fps")) is int and spec["fps"] > 0):
            try:
                shot_spec.resolve(shot, spec)
            except ValueError as exc:
                errors.append(str(exc))
        if type(shot.get("fast_slot", pos + 1)) is not int:
            errors.append(f"{sid}: fast_slot 须为整数")
        else:
            name = shot_spec.fast_stem(shot, pos + 1).casefold()
            if name in names:
                errors.append(f"{sid}: 剪辑片文件名冲突 {name}")
            names.add(name)
        if "subtitle_timing" in shot:
            try:
                validate_subtitle_timing(shot["subtitle_timing"], len(shot.get("lines") or []))
            except ValueError as exc:
                errors.append(f"{sid}: {exc}")
        if "subtitle_mask" in shot:
            from local_speedup import subtitle_mask_filter

            try:
                subtitle_mask_filter(shot["subtitle_mask"])
            except ValueError as exc:
                errors.append(f"{sid}: {exc}")
        if not isinstance(shot.get("seed"), int) or isinstance(shot.get("seed"), bool):
            errors.append(f"{sid}: seed 必须是整数")
        for key in ("kf_prompt", "motion_prompt", "audio_prompt"):
            if not str(shot.get(key) or "").strip():
                errors.append(f"{sid}: {key} 不能为空")

        kf = str(shot.get("kf_prompt") or "").strip()
        if style and kf and not kf.startswith(style):
            errors.append(f"{sid}: kf_prompt 未以 style 原文开头（画面风格会漂移）")
        present = 0
        for cid, desc in characters.items():
            desc = str(desc or "").strip()
            if not desc:
                continue
            if desc in kf:
                present += 1
            elif len(desc) > 12 and desc[:12] in kf:
                errors.append(f"{sid}: kf_prompt 里的 characters.{cid} 与原文不一致（请逐字复制）")
        if characters and kf and present == 0 and shot.get("cast_ids") != []:
            errors.append(f"{sid}: kf_prompt 没有包含任何 characters 描述（人物会变样）")

        if not only or sid in only:
            if shot.get("h3_prompt") and not i2v:
                errors.append(f"{sid}: h3_prompt 引用了首帧，请使用 --i2v")
            if i2v and not str(shot.get("first_frame") or "").strip():
                errors.append(f"{sid}: 缺少 first_frame，无法生成 I2V 工作流")

        for item in declared(shot, data):
            warnings.append(f"{sid} 宣传事实待核实 " + "、".join(item["reasons"]))
        for line in shot.get("lines") or []:
            line_str = str(line)
            n = speech_chars(line_str)
            if n > LINE_SOFT_LIMIT:
                level = "超出上限" if n > LINE_HARD_LIMIT else "偏长"
                warnings.append(f"{sid}: 台词「{line}」{n} 字{level}（建议 ≤{LINE_SOFT_LIMIT}，上限 {LINE_HARD_LIMIT}）")
            for claim in forbidden_claims:
                if normalized(claim) and normalized(claim) in normalized(line_str):
                    errors.append(f"{sid}: 台词「{line}」触发事实边界禁词「{claim}」")

        word = _has_speed_word(shot.get("audio_prompt"))
        if word:
            warnings.append(f"{sid}: audio_prompt 含「{word}」，生成阶段应保持正常语速（禁止二次提速）")
        audio_str = str(shot.get("audio_prompt") or "")
        for claim in forbidden_claims:
            if normalized(claim) and normalized(claim) in normalized(audio_str):
                errors.append(f"{sid}: audio_prompt 触发事实边界禁词「{claim}」")

        if pos == 0 and require_storefront:
            opening_text = (str(shot.get("motion_prompt") or "") + " " +
                            str(shot.get("kf_prompt") or "")).lower()
            if not any(w in opening_text for w in OPENING_WORDS):
                warnings.append(f"{sid}: 第一镜未见门头/环境关键词（门头递进模板：门头·门牌 → 店的环境 → 再进入情节），请人工确认开场")

        if not shot.get("lines") and not shot.get("no_dialogue"):
            warnings.append(f"{sid}: 缺少 lines 字段，run-project 将无法自动台词质检（老项目可从 subtitle[].text 迁移）")

    edit_errors, edit_warnings = check_editability(data)
    errors += edit_errors
    warnings += edit_warnings
    av_errors, av_warnings = check_av_cast(data)
    errors += av_errors
    warnings += av_warnings
    # v3 规则即代码（R-H3-01 中文台词只出现一次 / R-H3-02 句间静默 / R-H3-05 人数锚），见 rules.py
    rule_errors, rule_warnings = rules.run("shots", data)
    errors += rule_errors
    warnings += rule_warnings
    return errors, warnings


def report(errors: list[str], warnings: list[str], label: str = "[check]") -> None:
    for w in warnings:
        print(f"{label} 提示: {w}")
    for e in errors:
        print(f"{label} 错误: {e}")
    if not errors:
        print(f"{label} shots.json 校验通过（{len(warnings)} 条提示）")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="shots.json 校验")
    ap.add_argument("shots", help="shots.json 路径")
    ap.add_argument("--i2v", action="store_true", help="按图生视频校验（每段必须有 first_frame）")
    a = ap.parse_args()
    path = Path(a.shots).resolve()
    if not path.is_file():
        raise SystemExit(f"[check] shots.json 不存在: {path}")
    errors, warnings = check(json.loads(path.read_text(encoding="utf-8-sig")), a.i2v)
    report(errors, warnings)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
