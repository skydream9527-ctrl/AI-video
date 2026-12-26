#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""episode.json 镜头级 overrides（设计稿 §4.1）：修复写在创意源里，重编译不丢。

每镜可带：
  "overrides": [
    {"field": "audio_rules_en", "op": "prepend", "value": "TWO LINES ONLY, ...",
     "reason": "ep_05 shot_03 第二句念两遍", "incident": "P23", "at": "2026-12-21"}
  ]

可覆盖字段：
  audio_rules_en   prepend（插在 "Audio:" 之后置顶；只许 prepend，R-H3-04） 英文
  kf_extra_en      append                                            英文
  motion_extra_en  append                                            英文
  negative_extra   append（进 story_cards 生图 negative）            英文，字符串或列表
  dialogue_timing  set：[{"line": 2, "start_s": 4.5, "end_s": 6.5}]  line 从 1 起
  denoise          set：0~1                                          生图重绘强度
  seed_start       set：整数                                         本镜 H3 起始 seed
  subtitle_mask    set：成片比例框 {x,y,w,h}                         仅在变速时修补画内字幕
  subtitle_timing  set：{fast_sha,spans} 逐句最终字幕在变速片内的起止秒数

每条必须带 reason；未知字段、缺 reason、英文字段里混中文一律报错停下。
应用后编译器照常跑全部规则，override 不能绕过规则。
"""
from __future__ import annotations

import math
import re

from rules import CJK_RUN_RE

FIELD_OPS: dict[str, tuple[str, ...]] = {
    "audio_rules_en": ("prepend",),
    "kf_extra_en": ("append",),
    "motion_extra_en": ("append",),
    "negative_extra": ("append",),
    "dialogue_timing": ("set",),
    "denoise": ("set",),
    "seed_start": ("set",),
    "subtitle_mask": ("set",),
    "subtitle_timing": ("set",),
}
ENGLISH_FIELDS = {"audio_rules_en", "kf_extra_en", "motion_extra_en", "negative_extra"}
AUDIO_PREFIX = "Audio:"


def _fail(where: str, idx: int, msg: str) -> None:
    raise SystemExit(f"[compile] {where} overrides[{idx}]: {msg}")


def validate_subtitle_timing(value, line_count: int | None = None) -> None:
    """编译和直接读取旧项目 shots.json 时使用相同的校时规则。"""
    spans = value.get("spans") if isinstance(value, dict) else None
    if (not isinstance(spans, list) or not spans
            or not isinstance(value.get("fast_sha"), str)
            or not re.fullmatch("[0-9a-f]{64}", value["fast_sha"])):
        raise ValueError("subtitle_timing 需要变速片 fast_sha 和逐句 spans")
    if line_count is not None and len(spans) != line_count:
        raise ValueError("subtitle_timing 必须逐句对应台词")
    end = 0
    for pair in spans:
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(type(t) in (int, float) and math.isfinite(t) for t in pair)
                or not end <= pair[0] < pair[1]):
            raise ValueError("subtitle_timing 字幕区间应按时间排列且不重叠")
        end = pair[1]


def _check_value(where: str, idx: int, field: str, value) -> None:
    if field in ENGLISH_FIELDS:
        items = value if isinstance(value, list) else [value]
        if not items or not all(isinstance(v, str) and v.strip() for v in items):
            _fail(where, idx, f"{field} 的 value 必须是非空英文字符串")
        if any(CJK_RUN_RE.search(v) for v in items):
            _fail(where, idx, f"{field} 只能写英文（中文会让 H3 念出来，见 R-H3-01）")
        if field != "negative_extra" and isinstance(value, list):
            _fail(where, idx, f"{field} 的 value 必须是字符串")
    elif field == "subtitle_mask":
        from local_speedup import subtitle_mask_filter

        try:
            subtitle_mask_filter(value)
        except ValueError as exc:
            _fail(where, idx, str(exc))
    elif field == "subtitle_timing":
        try:
            validate_subtitle_timing(value)
        except ValueError as exc:
            _fail(where, idx, str(exc))
    elif field == "denoise":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
            _fail(where, idx, "denoise 必须是 (0, 1] 之间的数")
    elif field == "seed_start":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            _fail(where, idx, "seed_start 必须是非负整数")
    elif field == "dialogue_timing":
        if not isinstance(value, list) or not value:
            _fail(where, idx, 'dialogue_timing 必须是 [{"line": 2, "start_s": 4.5, "end_s": 6.5}] 形式的列表')
        for t in value:
            ok = (isinstance(t, dict) and isinstance(t.get("line"), int) and t["line"] >= 1
                  and all(isinstance(t.get(k), (int, float)) and not isinstance(t.get(k), bool)
                          for k in ("start_s", "end_s"))
                  and 0 <= t["start_s"] < t["end_s"])
            if not ok:
                _fail(where, idx, f"dialogue_timing 项无效: {t}（需 line≥1 且 0 ≤ start_s < end_s）")


def validate(shot: dict, where: str) -> list[dict]:
    """校验并返回本镜 overrides（补全 op）；不合规直接 SystemExit。"""
    raw = shot.get("overrides") or []
    if not isinstance(raw, list):
        raise SystemExit(f"[compile] {where}: overrides 必须是列表")
    result = []
    for idx, ov in enumerate(raw):
        if not isinstance(ov, dict):
            _fail(where, idx, "每条 override 必须是对象")
        field = ov.get("field")
        if field not in FIELD_OPS:
            _fail(where, idx, f"不支持的字段 {field!r}；可用: {', '.join(FIELD_OPS)}")
        ops = FIELD_OPS[field]
        op = ov.get("op") or (ops[0] if len(ops) == 1 else None)
        if op not in ops:
            _fail(where, idx, f"{field} 的 op 必须是 {' / '.join(ops)}")
        if not str(ov.get("reason") or "").strip():
            _fail(where, idx, "缺少 reason（写清楚为什么改、对应哪次事故）")
        _check_value(where, idx, field, ov.get("value"))
        result.append({**ov, "op": op})
    return result


def _values(ovs: list[dict], field: str, op: str) -> list:
    out: list = []
    for ov in ovs:
        if ov["field"] == field and ov["op"] == op:
            value = ov["value"]
            out.extend(value if isinstance(value, list) else [value])
    return [v.strip() if isinstance(v, str) else v for v in out]


def last_set(ovs: list[dict], field: str):
    """set 类字段取最后一条的 value 原样（后写的覆盖先写的，列表不展开）；没有返回 None。"""
    values = [ov["value"] for ov in ovs if ov["field"] == field and ov["op"] == "set"]
    return values[-1] if values else None


def apply_dialogue_timing(dialogues: list[dict], ovs: list[dict], where: str) -> list[dict]:
    """按 dialogue_timing 改台词起止（line 按有台词的句子从 1 计），返回新列表。"""
    timing = last_set(ovs, "dialogue_timing")
    spoken_idx = [i for i, d in enumerate(dialogues) if str(d.get("text") or "").strip()]
    if not timing:
        return [dict(d) for d in dialogues]
    out = [dict(d) for d in dialogues]
    for t in timing:
        if t["line"] > len(spoken_idx):
            raise SystemExit(f"[compile] {where}: dialogue_timing 指向第 {t['line']} 句，本镜只有 {len(spoken_idx)} 句")
        target = out[spoken_idx[t["line"] - 1]]
        target["start_s"], target["end_s"] = float(t["start_s"]), float(t["end_s"])
    return out


def apply_audio(audio_prompt: str, ovs: list[dict]) -> str:
    """audio_rules_en 按书写顺序整体插在 "Audio:" 之后（严格规则置顶：长提示词会稀释尾部约束，P22）。"""
    prepends = _values(ovs, "audio_rules_en", "prepend")
    if not prepends:
        return audio_prompt
    head = " ".join(prepends)
    if audio_prompt.startswith(AUDIO_PREFIX):
        return f"{AUDIO_PREFIX} {head} {audio_prompt[len(AUDIO_PREFIX):].lstrip()}"
    return f"{head} {audio_prompt}"


def apply_extra(prompt: str, ovs: list[dict], field: str) -> str:
    extras = _values(ovs, field, "append")
    return f"{prompt.rstrip()} {' '.join(extras)}" if extras else prompt


def negative_extra(ovs: list[dict]) -> list[str]:
    return _values(ovs, "negative_extra", "append")


def summary(ovs: list[dict]) -> list[dict]:
    """写进 shots.json 的留痕：字段、操作、原因、事故号（不含 value，value 已体现在提示词里）。"""
    return [{k: ov[k] for k in ("field", "op", "reason", "incident", "at") if ov.get(k)} for ov in ovs]
