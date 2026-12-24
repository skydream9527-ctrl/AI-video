#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MiniMax H3 官方首帧图生视频（I2VA）提示词。镜头写了 h3_action 才启用，其余镜头沿用旧格式。

2026-12-23 ep_05 复测后试用。台词放入 <d>…</d>，动作使用正向描述。
H3 用 BasicGuider、cfg=1，没有负面分支。画面和声音效果待同输入对照验证。

h3_action 只写英文和看得见的动作，运镜也写进句子，用 {1} {2} 标出台词位置，例如：
  "The camera pushes in with small amplitude at slow speed as A-Xing looks up. {1} He sits back."
编译器补首帧对齐句、人物站位、说话人编号、音色和两个音频字段，check 为规则 R-H3-07。
"""
from __future__ import annotations

import re

from rules import CJK_RUN_RE, NUMBER_WORDS, split_negations

ALIGNMENT = ("For the target video, at 0.00 seconds into the target video, "
             "<Picture 1> (from [Shot 1]) is fully referenced.")
LANGUAGE = "[Chinese]"
TERMINAL = "。！？….!?"
MARK_RE = re.compile(r"\{(\d+)\}")
# 连同缺少 >、大小写或空格不规范的标签一起取出，按实际顺序核对开闭标签。
SPEECH_TAG_RE = re.compile(r"<\s*/?\s*d\b\s*>?", re.IGNORECASE)
SPEECH_RE = re.compile(r"<d>(.*?)</d>", re.DOTALL)
NEGATION_RE = re.compile(
    r"\b(?:no|not|nor|never|neither|nothing|nobody|none|without|avoid|cannot)\b|n't\b", re.IGNORECASE)
# 这两类 override 与手写提示词只作用于旧格式，混用会静默失效
LEGACY_OVERRIDES = ("audio_rules_en", "motion_extra_en")
LEGACY_FIELDS = ("motion_prompt", "audio_prompt")


def _article(phrase: str) -> str:
    return f"{'an' if phrase[:1].lower() in 'aeiou' else 'a'} {phrase}"


def _name(char: dict, cid: str) -> str:
    return str(char.get("name_en") or cid).split(",")[0].strip()


def _positive(text: object) -> str:
    return split_negations(str(text or ""))[0]


def _people(cast_ids: list[str], char_map: dict, positions: dict) -> str:
    if not cast_ids:
        return ""
    count = len(cast_ids)
    word = next((w for w, n in NUMBER_WORDS.items() if n == count), str(count))
    noun = "figure is" if count == 1 else "figures are"
    who = "; ".join(f"{_name(char_map[c], c)}, {positions[c].strip().rstrip('.')}" for c in cast_ids)
    return f"Exactly {word} {noun} in frame: {who}."


def _speeches(dialogues: list[dict], char_map: dict) -> list[str]:
    ids: dict[str, str] = {}
    spoken = []
    for line in dialogues:
        cid = line["speaker_id"]
        char = char_map[cid]
        who = _name(char, cid)
        if cid not in ids:
            ids[cid] = f"(S{len(ids) + 1})"
            voice = _positive(line.get("voice") or char.get("voice_en")) or "natural Mandarin voice"
            who = f"{who}, with {_article(voice)}"
        tone = _positive(line.get("tone"))
        manner = f" in {_article(tone)} tone" if tone else ""
        text = line["text"].strip()
        end = "" if text[-1] in TERMINAL else "。"
        spoken.append(f"{who} {ids[cid]} says{manner}: <d>{LANGUAGE} {text}{end}</d>")
    return spoken


def compose(shot: dict, cast_ids: list[str], char_map: dict, override_fields: list[str], where: str) -> str:
    """把一镜创意源拼成官方格式；shot.dialogues 须已应用时间类 override。"""
    clash = [f for f in override_fields if f in LEGACY_OVERRIDES] + [f for f in LEGACY_FIELDS if shot.get(f)]
    if clash:
        raise ValueError(f"{where} 使用 h3_action 时 {'、'.join(clash)} 不会生效，请删除并改写 h3_action")
    positions = shot.get("h3_cast_positions", shot.get("cast_positions")) or {}
    if cast_ids and not shot.get("cast_positions"):
        raise ValueError(f"{where} 使用 h3_action 时须填 cast_positions，让人物与首帧对应")
    action = str(shot["h3_action"] or "").strip()
    dialogues = [d for d in shot.get("dialogues") or [] if str(d.get("text") or "").strip()]
    wanted = [str(i) for i in range(1, len(dialogues) + 1)]
    if not action or MARK_RE.findall(action) != wanted:
        marks = " ".join(f"{{{i}}}" for i in wanted) or "（本镜无台词，不写标记）"
        raise ValueError(f"{where} h3_action 须按顺序各写一次台词标记 {marks}")
    speeches = _speeches(dialogues, char_map)
    body = MARK_RE.sub(lambda m: speeches[int(m.group(1)) - 1], action)
    shot_type = str(shot.get("h3_shot_type") or shot.get("shot_type") or "medium shot").strip()
    opening = (f"[Shot 1] Live-action, cinematic, {_article(shot_type)} continues from <Picture 1>, keeping every "
               "face, hairstyle and outfit, the room layout and the lighting as shown.")
    ambience = (_positive(shot.get("ambience")) or "quiet natural indoor room tone").rstrip(".")
    soundscape = f"{ambience[:1].upper()}{ambience[1:]} continues evenly from start to finish."
    if dialogues:
        soundscape += " After the spoken words, room tone and quiet breathing carry the rest of the clip."
    description = " ".join(filter(None, [opening, _people(cast_ids, char_map, positions), body]))
    return "\n\n".join([ALIGNMENT, f"integrated_multimodal_description: {description}",
                        f"overall_soundscape: {soundscape}", "non_diegetic_music: N/A"])


def _bare(text: str) -> str:
    return text.strip().rstrip(TERMINAL)


def check(data: dict) -> list[str]:
    """R-H3-07：对齐句在最前，每句台词按顺序各占一个 <d>，标签外只有正向英文。"""
    problems = []
    for shot in data.get("shots") or []:
        text = shot.get("h3_prompt")
        if text is None:
            continue
        found = []
        if not text.startswith(ALIGNMENT + "\n\n"):
            found.append("首帧对齐句不在最前")
        spoken = SPEECH_RE.findall(text)
        lines = [str(x) for x in shot.get("lines") or []]
        if SPEECH_TAG_RE.findall(text) != ["<d>", "</d>"] * len(lines):
            found.append("每句台词须有成对的 <d> 和 </d>，不可嵌套或另加标签")
        elif ([_bare(s[len(LANGUAGE):]) for s in spoken] != [_bare(x) for x in lines]
              or any(not s.startswith(LANGUAGE + " ") for s in spoken)):
            found.append("<d> 内的台词与 lines 不一致")
        if re.search(r"</d>\s*[,.;:!?，。；：！？]", text):
            found.append("</d> 后多了标点")
        rest = SPEECH_RE.sub("", text)
        if CJK_RUN_RE.search(rest):
            found.append("<d> 以外还有中文")
        bans = sorted({m.group(0).lower() for m in NEGATION_RE.finditer(rest)})
        if bans:
            found.append(f"含否定词 {'、'.join(bans)}；H3 没有负面分支，请改写成画面里应有的样子")
        problems.extend(f"[R-H3-07] {shot.get('id')}: {item}" for item in found)
    return problems
